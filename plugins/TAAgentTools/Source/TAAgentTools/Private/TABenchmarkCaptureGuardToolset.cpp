#include "TABenchmarkCaptureGuardToolset.h"

#include "Editor.h"
#include "Editor/EditorEngine.h"
#include "EditorViewportClient.h"
#include "LevelEditorViewport.h"

#include "EngineGlobals.h"

#include "Misc/CoreDelegates.h"
#include "UnrealClient.h"

namespace TABenchmarkCaptureGuardPrivate
{
    // Stage 21.2 守卫所有权记录（单例，spec section 二十七）。
    // BoundViewportClient 是运行时身份证明：Begin 时绑定的实际
    // active viewport client 指针。仅存在于 C++ 运行时，绝不进入
    // JSON / sidecar / proof hash。与 21.1 的激活记录相同的纪律。
    struct FGuardRecord
    {
        bool bActive = false;
        bool bMonitorAttached = false;
        FString OwnerAttemptId;
        FString BenchmarkDefinitionId;
        FString CameraObjectPath;
        FLevelEditorViewportClient* BoundViewportClient = nullptr;
        FTABenchmarkViewportState BoundViewportState;
        // OnEndFrame observation attempts（End 的 final synchronous
        // read-back 不计入 —— frameSampleCount 专指 engine-frame
        // callbacks，冻结的 zero-sample gate 契约不变）。
        int64 FrameSampleCount = 0;
        uint64 FirstObservedEngineFrame = 0;
        uint64 LastObservedEngineFrame = 0;
        bool bDriftObserved = false;
        FString DriftReasonCode;
    };

    static FGuardRecord GRecord;
    static TMap<FString, FGuardRecord> GCompletedLineages;
    static FDelegateHandle GFrameDelegateHandle;

    // Attempt id ASCII 权威：与 21.1 完全相同的显式 ASCII 区间
    // （FChar::IsAlnum 的 Unicode 语义绝不作为 grammar 权威）。
    static bool IsAsciiAlphaNumeric(const TCHAR Char)
    {
        return (Char >= TEXT('A') && Char <= TEXT('Z'))
            || (Char >= TEXT('a') && Char <= TEXT('z'))
            || (Char >= TEXT('0') && Char <= TEXT('9'));
    }

    // Attempt id 契约：首字符 [A-Za-z0-9]，其余 [A-Za-z0-9._-]，
    // 总长 1..128 —— 与冻结的 16.1 / 21.1 契约一致。
    static bool IsValidAttemptId(const FString& Id)
    {
        if (Id.IsEmpty() || Id.Len() > 128)
        {
            return false;
        }
        if (!IsAsciiAlphaNumeric(Id[0]))
        {
            return false;
        }
        for (int32 Index = 1; Index < Id.Len(); ++Index)
        {
            const TCHAR Char = Id[Index];
            if (!IsAsciiAlphaNumeric(Char) && Char != TEXT('.')
                && Char != TEXT('_') && Char != TEXT('-'))
            {
                return false;
            }
        }
        return true;
    }

    static FTABenchmarkViewportState EmptyViewportState()
    {
        FTABenchmarkViewportState State;
        // Transform 空数组、Fov 0、Width/Height 0 = 空表示。
        return State;
    }

    // 读取当前 ACTIVE Level Editor viewport（只读）——与 21.1 完全
    // 相同的纪律：只用 GCurrentLevelEditingViewportClient；无 active
    // / 非透视 / PIE 进行中 / 尺寸不可读 -> false（绝不随机挑第一个
    // viewport）。OutClient（可选）回传实际读取的 client 身份指针。
    static bool ReadActiveLevelEditorViewportState(
        FTABenchmarkViewportState& OutState,
        FLevelEditorViewportClient** OutClient = nullptr)
    {
        OutState = EmptyViewportState();
        if (OutClient)
        {
            *OutClient = nullptr;
        }

        if (!GEditor || GEditor->IsPlaySessionInProgress())
        {
            return false;
        }

        FLevelEditorViewportClient* Client =
            GCurrentLevelEditingViewportClient;
        if (OutClient)
        {
            *OutClient = Client;
        }
        if (!Client || !Client->IsPerspective())
        {
            return false;
        }

        const FVector Location = Client->GetViewLocation();
        const FRotator Rotation = Client->GetViewRotation();

        OutState.Transform = {
            static_cast<float>(Location.X),
            static_cast<float>(Location.Y),
            static_cast<float>(Location.Z),
            static_cast<float>(Rotation.Pitch),
            static_cast<float>(Rotation.Yaw),
            static_cast<float>(Rotation.Roll),
        };
        OutState.Fov = Client->ViewFOV;

        if (!Client->Viewport)
        {
            return false;
        }
        const FIntPoint Size = Client->Viewport->GetSizeXY();
        if (Size.X <= 0 || Size.Y <= 0)
        {
            return false;
        }
        OutState.Width = Size.X;
        OutState.Height = Size.Y;
        return true;
    }

    // 统一 observation / violation check（OnEndFrame 逐帧路径与 End
    // 的 final synchronous read-back 共用）。确定性优先级
    // （first-violation-wins，永久 latch）：
    //   0. viewport observability —— 本次 observation 必须完整读取
    //      active viewport（PIE / 无 active viewport / 非透视 /
    //      Client->Viewport 不可用 / 尺寸无效），任一缺失 ->
    //      BENCHMARK_CAPTURE_GUARD_VIEWPORT_UNAVAILABLE；
    //   1. viewport identity —— active client 指针 != Begin 绑定
    //      -> BENCHMARK_CAPTURE_VIEWPORT_IDENTITY_CHANGED；
    //   2. transform / FOV -> BENCHMARK_CAPTURE_VIEW_STATE_CHANGED；
    //   3. resolution -> BENCHMARK_CAPTURE_VIEWPORT_RESOLUTION_CHANGED。
    // 一旦 latch，后续 observation 绝不覆盖首个原因（即使 viewport
    // 之后恢复可读且完全回到 benchmark state，proof 也永久失效）。
    // 调用方保证：GRecord.bActive 且尚未归档。
    static void ObserveAndCheckOnce()
    {
        if (GRecord.bDriftObserved)
        {
            // Latched：首个违规原因永久保持。
            return;
        }

        auto Latch = [](const TCHAR* ReasonCode)
        {
            GRecord.bDriftObserved = true;
            GRecord.DriftReasonCode = ReasonCode;
        };

        // 0. Observability 先行（优先级最高）：不可读的 sample 是
        // guard-window violation，绝不是被跳过的检查 —— 任何无法
        // 完整验证的 interval 都使整个 capture window 不可
        // machine-prove（Stage 21.2 根 contract：ENTIRE window）。
        if (!GEditor || GEditor->IsPlaySessionInProgress())
        {
            Latch(TEXT("BENCHMARK_CAPTURE_GUARD_VIEWPORT_UNAVAILABLE"));
            return;
        }

        FLevelEditorViewportClient* Client =
            GCurrentLevelEditingViewportClient;
        if (!Client || !Client->IsPerspective())
        {
            Latch(TEXT("BENCHMARK_CAPTURE_GUARD_VIEWPORT_UNAVAILABLE"));
            return;
        }

        if (!Client->Viewport)
        {
            Latch(TEXT("BENCHMARK_CAPTURE_GUARD_VIEWPORT_UNAVAILABLE"));
            return;
        }
        const FIntPoint Size = Client->Viewport->GetSizeXY();
        if (Size.X <= 0 || Size.Y <= 0)
        {
            Latch(TEXT("BENCHMARK_CAPTURE_GUARD_VIEWPORT_UNAVAILABLE"));
            return;
        }

        // 1. 身份：active viewport client 必须仍是 Begin 绑定的
        // client（用户切走再切回也永久 latch —— 切换本身即漂移）。
        if (Client != GRecord.BoundViewportClient)
        {
            Latch(TEXT("BENCHMARK_CAPTURE_VIEWPORT_IDENTITY_CHANGED"));
            return;
        }

        FTABenchmarkViewportState State = EmptyViewportState();
        const FVector Location = Client->GetViewLocation();
        const FRotator Rotation = Client->GetViewRotation();
        State.Transform = {
            static_cast<float>(Location.X),
            static_cast<float>(Location.Y),
            static_cast<float>(Location.Z),
            static_cast<float>(Rotation.Pitch),
            static_cast<float>(Rotation.Yaw),
            static_cast<float>(Rotation.Roll),
        };
        State.Fov = Client->ViewFOV;
        State.Width = Size.X;
        State.Height = Size.Y;

        // 2. 视图状态：transform（6 元素 exact）+ fov 必须与绑定
        // 初始状态 exact 相等（与 21.1 相同的 canonical exact
        // equality，无 epsilon）。
        if (State.Fov != GRecord.BoundViewportState.Fov
            || State.Transform != GRecord.BoundViewportState.Transform)
        {
            Latch(TEXT("BENCHMARK_CAPTURE_VIEW_STATE_CHANGED"));
            return;
        }

        // 3. 分辨率：width / height 必须与绑定初始状态 exact 相等。
        if (State.Width != GRecord.BoundViewportState.Width
            || State.Height != GRecord.BoundViewportState.Height)
        {
            Latch(TEXT("BENCHMARK_CAPTURE_VIEWPORT_RESOLUTION_CHANGED"));
            return;
        }
    }

    // 逐帧路径：每个 OnEndFrame sample 都是一次完整 observation
    // attempt。FrameSampleCount 专指 OnEndFrame 实际执行了多少个
    // engine-frame observation attempt —— 不可读 sample 仍计入
    // attempt 数，但会永久 latch 违规（proof 失效），绝不静默跳过。
    static void SampleFrameAndCheckDrift()
    {
        ++GRecord.FrameSampleCount;
        if (GRecord.FirstObservedEngineFrame == 0)
        {
            GRecord.FirstObservedEngineFrame = GFrameNumber;
        }
        GRecord.LastObservedEngineFrame = GFrameNumber;

        ObserveAndCheckOnce();
    }

    // 把 GRecord 的证明字段填进 End 结果（Begin 幂等路径与 End 共用
    // 的读取；绝不做任何 mutation）。
    static void FillProofFields(FTABenchmarkCaptureGuardEndResult& Result,
                                const FGuardRecord& Record)
    {
        Result.BoundViewportState = Record.BoundViewportState;
        Result.FrameSampleCount = Record.FrameSampleCount;
        Result.FirstObservedEngineFrame =
            static_cast<int64>(Record.FirstObservedEngineFrame);
        Result.LastObservedEngineFrame =
            static_cast<int64>(Record.LastObservedEngineFrame);
        Result.bDriftObserved = Record.bDriftObserved;
        Result.DriftReasonCode = Record.DriftReasonCode;
    }
}

void UTABenchmarkCaptureGuardToolset::GuardEngineEndFrame()
{
    using namespace TABenchmarkCaptureGuardPrivate;

    if (!GRecord.bActive || !GRecord.bMonitorAttached)
    {
        return;
    }
    SampleFrameAndCheckDrift();
}

FTABenchmarkCaptureGuardBeginResult
UTABenchmarkCaptureGuardToolset::BeginBenchmarkCaptureGuard(
    const FString& CaptureAttemptId,
    const FString& BenchmarkDefinitionId,
    const FString& CameraObjectPath)
{
    using namespace TABenchmarkCaptureGuardPrivate;

    FTABenchmarkCaptureGuardBeginResult Result;
    Result.CaptureAttemptId = CaptureAttemptId;
    Result.BenchmarkDefinitionId = BenchmarkDefinitionId;
    Result.CameraObjectPath = CameraObjectPath;

    // 失败闭包：bound state 尽力读取（不可读时空表示），所有权字段
    // 如实反映记录归属。守卫绝不调用 setter —— 失败路径零 mutation。
    auto Fail = [&](const TCHAR* ReasonCode, const FString& Message,
                    bool bOwned, const FString& Owner,
                    const FTABenchmarkViewportState& Bound)
    {
        Result.bSuccess = false;
        Result.Status = TEXT("failed");
        Result.ReasonCode = ReasonCode;
        Result.Message = Message;
        Result.bOwnedByThisAttempt = bOwned;
        Result.OwnerAttemptId = Owner;
        Result.BoundViewportState = Bound;
        Result.bFrameMonitorAttached = false;
        return Result;
    };

    // 读取当前 viewport（绑定候选）。同时捕获实际 active client 的
    // 身份指针（Begin 必须绑定实际被监视的 viewport 身份，绝不猜测）。
    FTABenchmarkViewportState CurrentViewport;
    FLevelEditorViewportClient* ActiveClient = nullptr;
    const bool bViewportReadable =
        ReadActiveLevelEditorViewportState(CurrentViewport, &ActiveClient);
    const FTABenchmarkViewportState CurrentOrEmpty =
        bViewportReadable ? CurrentViewport : EmptyViewportState();

    if (!IsValidAttemptId(CaptureAttemptId))
    {
        return Fail(
            TEXT("CAPTURE_ATTEMPT_ID_INVALID"),
            TEXT("strict attempt grammar ^[A-Za-z0-9][A-Za-z0-9._-]"
                 "{0,127}$ violated"),
            false, TEXT(""), CurrentOrEmpty);
    }

    // 已完成 lineage：永不重新 Begin（spec section 二十七）。
    if (const FGuardRecord* Lineage =
            GCompletedLineages.Find(CaptureAttemptId))
    {
        return Fail(
            TEXT("BENCHMARK_CAPTURE_GUARD_ALREADY_ENDED"),
            FString::Printf(
                TEXT("attempt %s already ended its guard lineage (never "
                     "re-begin a completed lineage)"),
                *CaptureAttemptId),
            false, Lineage->OwnerAttemptId, Lineage->BoundViewportState);
    }

    // 他人在持：绝不抢占（纯观察者也绝不覆盖他人的守卫记录）。
    if (GRecord.bActive && GRecord.OwnerAttemptId != CaptureAttemptId)
    {
        return Fail(
            TEXT("BENCHMARK_CAPTURE_GUARD_OWNED_BY_OTHER_ATTEMPT"),
            FString::Printf(
                TEXT("benchmark capture guard is owned by %s (no "
                     "preemption)"), *GRecord.OwnerAttemptId),
            false, GRecord.OwnerAttemptId, GRecord.BoundViewportState);
    }

    // 同一 attempt 的重复 Begin：三参数 lineage 绑定。任一不同 ->
    // ALREADY_ACTIVE，计数 / drift / 绑定初始状态绝不重置。
    if (GRecord.bActive)
    {
        if (GRecord.BenchmarkDefinitionId != BenchmarkDefinitionId)
        {
            return Fail(
                TEXT("BENCHMARK_CAPTURE_GUARD_ALREADY_ACTIVE"),
                FString::Printf(
                    TEXT("attempt %s may not begin a guard for a "
                         "different benchmark definition"),
                    *CaptureAttemptId),
                true, CaptureAttemptId, GRecord.BoundViewportState);
        }
        if (GRecord.CameraObjectPath != CameraObjectPath)
        {
            return Fail(
                TEXT("BENCHMARK_CAPTURE_GUARD_ALREADY_ACTIVE"),
                FString::Printf(
                    TEXT("attempt %s is bound to camera %s and may not "
                         "re-begin with camera %s"), *CaptureAttemptId,
                    *GRecord.CameraObjectPath, *CameraObjectPath),
                true, CaptureAttemptId, GRecord.BoundViewportState);
        }

        // 幂等成功：同三元组重复 Begin -> "active"，返回当前证明
        // 状态，绝不重置计数 / drift，绝不重新绑定身份。守卫是纯
        // 观察者，没有任何需要重放的 mutation。
        Result.bSuccess = true;
        Result.Status = TEXT("active");
        Result.Message = TEXT("");
        Result.ReasonCode = TEXT("");
        Result.bOwnedByThisAttempt = true;
        Result.OwnerAttemptId = CaptureAttemptId;
        Result.BoundViewportState = GRecord.BoundViewportState;
        Result.bFrameMonitorAttached = GRecord.bMonitorAttached;
        return Result;
    }

    // 首次 Begin：必须有一个可读的 active perspective viewport 才能
    // 绑定初始状态（fail closed）。
    if (!bViewportReadable)
    {
        return Fail(
            TEXT("BENCHMARK_CAPTURE_GUARD_VIEWPORT_UNAVAILABLE"),
            TEXT("no usable active Level Editor viewport (perspective "
                 "view, no PIE, readable size required)"),
            false, TEXT(""), CurrentOrEmpty);
    }

    // 创建记录：绑定身份指针 + 初始状态，挂 frame monitor。
    GRecord = FGuardRecord();
    GRecord.bActive = true;
    GRecord.bMonitorAttached = false;
    GRecord.OwnerAttemptId = CaptureAttemptId;
    GRecord.BenchmarkDefinitionId = BenchmarkDefinitionId;
    GRecord.CameraObjectPath = CameraObjectPath;
    GRecord.BoundViewportClient = ActiveClient;
    GRecord.BoundViewportState = CurrentViewport;

    GFrameDelegateHandle = FCoreDelegates::OnEndFrame.AddStatic(
        &UTABenchmarkCaptureGuardToolset::GuardEngineEndFrame);
    GRecord.bMonitorAttached = true;

    Result.bSuccess = true;
    Result.Status = TEXT("active");
    Result.Message = TEXT("");
    Result.ReasonCode = TEXT("");
    Result.bOwnedByThisAttempt = true;
    Result.OwnerAttemptId = CaptureAttemptId;
    Result.BoundViewportState = CurrentViewport;
    Result.bFrameMonitorAttached = true;
    return Result;
}

FTABenchmarkCaptureGuardStatus
UTABenchmarkCaptureGuardToolset::GetBenchmarkCaptureGuardStatus(
    const FString& CaptureAttemptId)
{
    using namespace TABenchmarkCaptureGuardPrivate;

    FTABenchmarkCaptureGuardStatus Result;
    Result.CaptureAttemptId = CaptureAttemptId;

    // 纯查询：尽力读取当前 viewport（不可读时空表示），绝不修复。
    FTABenchmarkViewportState CurrentViewport;
    const bool bViewportReadable =
        ReadActiveLevelEditorViewportState(CurrentViewport);
    const FTABenchmarkViewportState CurrentOrEmpty =
        bViewportReadable ? CurrentViewport : EmptyViewportState();

    if (!IsValidAttemptId(CaptureAttemptId))
    {
        Result.bSuccess = false;
        Result.Status = TEXT("failed");
        Result.Message =
            TEXT("strict attempt grammar violated");
        Result.CurrentViewportState = CurrentOrEmpty;
        return Result;
    }

    // 已完成 lineage：ended；所有权记录已关闭。
    if (const FGuardRecord* Lineage =
            GCompletedLineages.Find(CaptureAttemptId))
    {
        Result.bSuccess = true;
        Result.Message = TEXT("");
        Result.Status = TEXT("ended");
        Result.bOwnedByThisAttempt = false;
        Result.OwnerAttemptId = Lineage->OwnerAttemptId;
        Result.BenchmarkDefinitionId = Lineage->BenchmarkDefinitionId;
        Result.CameraObjectPath = Lineage->CameraObjectPath;
        Result.BoundViewportState = Lineage->BoundViewportState;
        Result.CurrentViewportState = CurrentOrEmpty;
        Result.FrameSampleCount = Lineage->FrameSampleCount;
        Result.FirstObservedEngineFrame =
            static_cast<int64>(Lineage->FirstObservedEngineFrame);
        Result.LastObservedEngineFrame =
            static_cast<int64>(Lineage->LastObservedEngineFrame);
        Result.bDriftObserved = Lineage->bDriftObserved;
        Result.DriftReasonCode = Lineage->DriftReasonCode;
        return Result;
    }

    if (GRecord.bActive)
    {
        Result.bSuccess = true;
        Result.Message = TEXT("");
        Result.Status = TEXT("active");
        Result.bOwnedByThisAttempt =
            GRecord.OwnerAttemptId == CaptureAttemptId;
        Result.OwnerAttemptId = GRecord.OwnerAttemptId;
        Result.BenchmarkDefinitionId = GRecord.BenchmarkDefinitionId;
        Result.CameraObjectPath = GRecord.CameraObjectPath;
        Result.BoundViewportState = GRecord.BoundViewportState;
        Result.CurrentViewportState = CurrentOrEmpty;
        Result.FrameSampleCount = GRecord.FrameSampleCount;
        Result.FirstObservedEngineFrame =
            static_cast<int64>(GRecord.FirstObservedEngineFrame);
        Result.LastObservedEngineFrame =
            static_cast<int64>(GRecord.LastObservedEngineFrame);
        Result.bDriftObserved = GRecord.bDriftObserved;
        Result.DriftReasonCode = GRecord.DriftReasonCode;
        return Result;
    }

    Result.bSuccess = true;
    Result.Message = TEXT("");
    Result.Status = TEXT("inactive");
    Result.bOwnedByThisAttempt = false;
    Result.CurrentViewportState = CurrentOrEmpty;
    return Result;
}

FTABenchmarkCaptureGuardEndResult
UTABenchmarkCaptureGuardToolset::EndBenchmarkCaptureGuard(
    const FString& CaptureAttemptId)
{
    using namespace TABenchmarkCaptureGuardPrivate;

    FTABenchmarkCaptureGuardEndResult Result;
    Result.CaptureAttemptId = CaptureAttemptId;

    if (!IsValidAttemptId(CaptureAttemptId))
    {
        Result.bSuccess = false;
        Result.Status = TEXT("failed");
        Result.ReasonCode = TEXT("CAPTURE_ATTEMPT_ID_INVALID");
        Result.Message = TEXT("strict attempt grammar violated");
        Result.BoundViewportState = EmptyViewportState();
        return Result;
    }

    // 已完成 lineage：幂等 noop（"ended"，bEnded=false，绝不重复
    // 终结已完成的 lineage）。
    if (const FGuardRecord* Lineage =
            GCompletedLineages.Find(CaptureAttemptId))
    {
        Result.bSuccess = true;
        Result.Status = TEXT("ended");
        Result.Message = TEXT("");
        Result.ReasonCode = TEXT("");
        Result.bEnded = false;
        Result.bOwnedByThisAttempt = false;
        Result.OwnerAttemptId = Lineage->OwnerAttemptId;
        FillProofFields(Result, *Lineage);
        return Result;
    }

    // 无记录：幂等 noop（"inactive"，零 mutation）。
    if (!GRecord.bActive)
    {
        Result.bSuccess = true;
        Result.Status = TEXT("inactive");
        Result.Message = TEXT("");
        Result.ReasonCode = TEXT("");
        Result.bEnded = false;
        Result.bOwnedByThisAttempt = false;
        Result.OwnerAttemptId = TEXT("");
        Result.BoundViewportState = EmptyViewportState();
        return Result;
    }

    // 非 owner：拒绝，绝不摘除 monitor、绝不修改记录（spec section
    // 二十七）。
    if (GRecord.OwnerAttemptId != CaptureAttemptId)
    {
        Result.bSuccess = false;
        Result.Status = TEXT("failed");
        Result.ReasonCode = TEXT("BENCHMARK_CAPTURE_GUARD_NOT_OWNER");
        Result.Message = FString::Printf(
            TEXT("attempt %s is not the owner of the active guard "
                 "record (monitor stays attached)"), *CaptureAttemptId);
        Result.bEnded = false;
        Result.bOwnedByThisAttempt = false;
        Result.OwnerAttemptId = GRecord.OwnerAttemptId;
        Result.BoundViewportState = GRecord.BoundViewportState;
        Result.FrameSampleCount = GRecord.FrameSampleCount;
        Result.FirstObservedEngineFrame =
            static_cast<int64>(GRecord.FirstObservedEngineFrame);
        Result.LastObservedEngineFrame =
            static_cast<int64>(GRecord.LastObservedEngineFrame);
        Result.bDriftObserved = GRecord.bDriftObserved;
        Result.DriftReasonCode = GRecord.DriftReasonCode;
        return Result;
    }

    // Owner End：在 monitor 仍 attached / guard 仍 active 时先做
    // 一次 final synchronous observation（blind tail 防线：最后一个
    // OnEndFrame sample 之后、End 之前发生的 viewport 变化 / 不可读
    // 必须被捕获并使 proof 失效）。FinalObservation 不计入
    // FrameSampleCount —— frameSampleCount 专指 OnEndFrame samples，
    // 冻结的 zero-sample gate（< 1 -> NO_FRAME_SAMPLES）契约不变。
    if (GRecord.bMonitorAttached && GFrameDelegateHandle.IsValid())
    {
        ObserveAndCheckOnce();
        FCoreDelegates::OnEndFrame.Remove(GFrameDelegateHandle);
        GFrameDelegateHandle.Reset();
        GRecord.bMonitorAttached = false;
    }

    // 零采样：fail closed（没有采样就没有证明，spec section 三十）。
    if (GRecord.FrameSampleCount < 1)
    {
        Result.bSuccess = false;
        Result.Status = TEXT("failed");
        Result.ReasonCode = TEXT("BENCHMARK_CAPTURE_GUARD_NO_FRAME_SAMPLES");
        Result.Message = TEXT("guard ended with zero frame samples (no "
                              "proof possible, fail closed)");
        Result.bEnded = true;
        Result.bOwnedByThisAttempt = true;
        Result.OwnerAttemptId = CaptureAttemptId;
        FillProofFields(Result, GRecord);
        FGuardRecord LineageRecord = GRecord;
        LineageRecord.BoundViewportClient = nullptr;
        GCompletedLineages.Add(CaptureAttemptId, LineageRecord);
        GRecord = FGuardRecord();
        return Result;
    }

    Result.bSuccess = true;
    Result.Status = TEXT("ended");
    Result.Message = TEXT("");
    Result.ReasonCode = TEXT("");
    Result.bEnded = true;
    Result.bOwnedByThisAttempt = true;
    Result.OwnerAttemptId = CaptureAttemptId;
    FillProofFields(Result, GRecord);

    // 完成 lineage：归档记录并清除所有权。归档副本绝不携带运行时
    // viewport 指针（与 21.1 相同的纪律：身份证明只属于运行时记录）。
    FGuardRecord LineageRecord = GRecord;
    LineageRecord.BoundViewportClient = nullptr;
    GCompletedLineages.Add(CaptureAttemptId, LineageRecord);
    GRecord = FGuardRecord();
    return Result;
}

void UTABenchmarkCaptureGuardToolset::ShutdownOwnedGuard()
{
    using namespace TABenchmarkCaptureGuardPrivate;

    // 摘除 TAAgent 自己挂的 frame monitor（绝不触碰其它 OnEndFrame
    // 消费者），清除所有权记录。纯观察者 shutdown：零 viewport
    // mutation，绝不写入任何状态。
    if (GRecord.bMonitorAttached && GFrameDelegateHandle.IsValid())
    {
        FCoreDelegates::OnEndFrame.Remove(GFrameDelegateHandle);
        GFrameDelegateHandle.Reset();
    }

    // 无论 monitor 是否挂起，记录都清除。
    GRecord = FGuardRecord();
}
