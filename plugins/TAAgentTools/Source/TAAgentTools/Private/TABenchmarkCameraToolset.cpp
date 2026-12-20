#include "TABenchmarkCameraToolset.h"

#include "Editor.h"
#include "Editor/EditorEngine.h"
#include "EditorViewportClient.h"
#include "LevelEditorViewport.h"

#include "Engine/World.h"
#include "EngineUtils.h"
#include "Camera/CameraActor.h"
#include "Camera/CameraComponent.h"

#include "UnrealClient.h"

namespace TABenchmarkCameraPrivate
{
    // Stage 21.1 激活所有权记录（单例，spec section 十九）。
    struct FActivationRecord
    {
        bool bActive = false;
        bool bReady = false;
        FString OwnerAttemptId;
        FString BenchmarkDefinitionId;
        FString CameraObjectPath;
        FTABenchmarkViewportState PreviousViewportState;
        FTABenchmarkViewportState ActivatedViewportState;
        FTABenchmarkCameraState TargetCameraState;
        // 运行时所有权身份（spec 补丁 B）：首次激活时绑定的实际
        // active viewport client 指针。仅存在于 C++ 运行时，绝不
        // 进入 JSON / sidecar / benchmarkDefinitionId。恢复与
        // shutdown 必须先证明当前 active client == 该指针，否则
        // 绝不调用 setter、绝不修改任何 viewport。
        FLevelEditorViewportClient* ActivatedViewportClient = nullptr;
    };

    static FActivationRecord GRecord;
    static TMap<FString, FActivationRecord> GCompletedLineages;

    // Attempt id ASCII 权威（spec 补丁 A）：FChar::IsAlnum 是
    // Unicode 语义（é / 中 / 全角数字１ / İ 都会被它接受），绝不
    // 能作为 attempt grammar 的判定依据。显式 ASCII 区间是唯一
    // 权威：'A'-'Z' / 'a'-'z' / '0'-'9'，其余一律拒绝。
    static bool IsAsciiAlphaNumeric(const TCHAR Char)
    {
        return (Char >= TEXT('A') && Char <= TEXT('Z'))
            || (Char >= TEXT('a') && Char <= TEXT('z'))
            || (Char >= TEXT('0') && Char <= TEXT('9'));
    }

    // Attempt id 契约（spec section 十四）：首字符 [A-Za-z0-9]，
    // 其余 [A-Za-z0-9._-]，总长 1..128 —— 与冻结的 16.1 契约一致。
    // 判定完全基于上方的显式 ASCII helper；FChar::IsAlnum 在本
    // grammar 中是被禁止的权威（Unicode 字母/数字必须被拒绝）。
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

    static FTABenchmarkCameraState EmptyCameraState()
    {
        FTABenchmarkCameraState State;
        // Transform 空数组、Fov 0 = 无目标的空表示（spec section
        // 二十一）。
        return State;
    }

    static FTABenchmarkViewportState EmptyViewportState()
    {
        FTABenchmarkViewportState State;
        // Transform 空数组、Fov 0、Width/Height 0 = 空表示。
        return State;
    }

    static bool ExactCameraStateEquals(const FTABenchmarkCameraState& A,
                                       const FTABenchmarkCameraState& B)
    {
        return A.Fov == B.Fov && A.Transform == B.Transform;
    }

    static bool ExactViewportStateEquals(
        const FTABenchmarkViewportState& A,
        const FTABenchmarkViewportState& B)
    {
        return A.Fov == B.Fov && A.Width == B.Width
            && A.Height == B.Height && A.Transform == B.Transform;
    }

    // 读取当前 ACTIVE Level Editor viewport（只读）。
    // 21.1 只用 active viewport：GCurrentLevelEditingViewportClient；
    // 无 active / 非透视 / PIE 进行中 / 尺寸不可读 -> false
    // （fail closed -> BENCHMARK_VIEWPORT_UNAVAILABLE，绝不随机挑
    // 第一个 viewport，绝不碰 UI 自动化 / console command）。
    // OutClient（可选）回传实际读取的 client 身份指针（spec 补丁
    // B）：激活必须绑定它，恢复 / shutdown 必须证明当前 active
    // client 与它同一，否则绝不写 viewport。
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

    // 把 viewport 状态写入 active viewport（21.1 唯一的 UE mutation；
    // 仅编辑器官方 API：SetViewLocation / SetViewRotation / ViewFOV，
    // 无 console command / 键盘 / UI 自动化 / 截图匹配）。
    static void ApplyViewportState(FLevelEditorViewportClient* Client,
                                   const FTABenchmarkViewportState& State)
    {
        if (!Client || State.Transform.Num() != 6)
        {
            return;
        }
        const FVector Location(
            State.Transform[0], State.Transform[1], State.Transform[2]);
        const FRotator Rotation(
            State.Transform[3], State.Transform[4], State.Transform[5]);
        Client->SetViewLocation(Location);
        Client->SetViewRotation(Rotation);
        Client->ViewFOV = State.Fov;
        Client->Invalidate();
    }

    // 对请求路径做 exact 匹配（spec section 七）：与冻结的 16.2.1
    // 相同语义 —— 精确对象路径查找 + 四种精确字符串身份比对。
    // 无名字搜索、无模糊匹配、无 viewport fallback；0 或 >1 命中都
    // fail closed。本工具集只读 Camera Actor，绝不写回。
    static ACameraActor* FindExplicitCameraActor(
        UWorld* World, const FString& ObjectPath)
    {
        if (ACameraActor* Found =
                FindObject<ACameraActor>(nullptr, *ObjectPath))
        {
            return Found;
        }

        if (!World)
        {
            return nullptr;
        }

        ACameraActor* Match = nullptr;
        int32 MatchCount = 0;

        for (TActorIterator<ACameraActor> It(World); It; ++It)
        {
            ACameraActor* Actor = *It;

            if (!IsValid(Actor) || Actor->IsTemplate())
            {
                continue;
            }

            const UClass* ActorClass = Actor->GetClass();

            const bool bExactInstance =
                Actor->GetPathName() == ObjectPath;
            const bool bExactClassObject =
                ActorClass && ActorClass->GetPathName() == ObjectPath;
            const bool bExactClassAsset =
                ActorClass
                && ActorClass->GetClassPathName().ToString() == ObjectPath;
            const bool bExactClassPackage =
                ActorClass && ActorClass->GetOutermost()
                && ActorClass->GetOutermost()->GetName() == ObjectPath;

            if (bExactInstance || bExactClassObject
                || bExactClassAsset || bExactClassPackage)
            {
                Match = Actor;
                ++MatchCount;
            }
        }

        // 0 或 >1 都视为未命中（歧义绝不猜测）。
        return MatchCount == 1 ? Match : nullptr;
    }

    // 从 Camera Actor 只读目标状态（transform + fov）。
    static bool ReadCameraActorState(ACameraActor* Camera,
                                     FTABenchmarkCameraState& OutState)
    {
        OutState = EmptyCameraState();

        if (!IsValid(Camera))
        {
            return false;
        }
        UCameraComponent* CameraComponent = Camera->GetCameraComponent();
        if (!CameraComponent)
        {
            return false;
        }

        const FVector Location = Camera->GetActorLocation();
        const FRotator Rotation = Camera->GetActorRotation();

        OutState.Transform = {
            static_cast<float>(Location.X),
            static_cast<float>(Location.Y),
            static_cast<float>(Location.Z),
            static_cast<float>(Rotation.Pitch),
            static_cast<float>(Rotation.Yaw),
            static_cast<float>(Rotation.Roll),
        };
        OutState.Fov = CameraComponent->FieldOfView;
        return true;
    }
}

FTABenchmarkCameraActivationResult
UTABenchmarkCameraToolset::ActivateBenchmarkCamera(
    const FString& CaptureAttemptId,
    const FString& BenchmarkDefinitionId,
    const FString& CameraObjectPath)
{
    using namespace TABenchmarkCameraPrivate;

    FTABenchmarkCameraActivationResult Result;
    Result.CaptureAttemptId = CaptureAttemptId;
    Result.BenchmarkDefinitionId = BenchmarkDefinitionId;
    Result.CameraObjectPath = CameraObjectPath;

    // 失败闭包：pre/target/post 尽力读取（不可读时空表示），
    // 所有权字段如实反映记录归属。
    auto Fail = [&](const TCHAR* ReasonCode, const FString& Message,
                    bool bOwned, const FString& Owner,
                    const FTABenchmarkViewportState& Pre,
                    const FTABenchmarkCameraState& Target,
                    const FTABenchmarkViewportState& Post)
    {
        Result.bSuccess = false;
        Result.Status = TEXT("failed");
        Result.ReasonCode = ReasonCode;
        Result.Message = Message;
        Result.bOwnedByThisAttempt = bOwned;
        Result.OwnerAttemptId = Owner;
        Result.PreActivationViewport = Pre;
        Result.TargetCameraState = Target;
        Result.PostActivationViewport = Post;
        Result.bViewportMatchesTarget = false;
        return Result;
    };

    // 读取当前 viewport（失败路径共用：尽力而为）。同时捕获实际
    // active client 的身份指针（spec 补丁 B：激活必须绑定实际激活
    // 的 viewport 身份，绝不猜测）。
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
            false, TEXT(""), CurrentOrEmpty, EmptyCameraState(),
            CurrentOrEmpty);
    }

    // 已完成 lineage：永不重新激活（spec section 十九）。
    if (const FActivationRecord* Lineage =
            GCompletedLineages.Find(CaptureAttemptId))
    {
        return Fail(
            TEXT("BENCHMARK_CAMERA_ALREADY_ACTIVATED"),
            FString::Printf(
                TEXT("attempt %s already completed its activation "
                     "lineage (never re-activate a completed lineage)"),
                *CaptureAttemptId),
            false, Lineage->OwnerAttemptId, CurrentOrEmpty,
            EmptyCameraState(), CurrentOrEmpty);
    }

    // 他人在持：绝不抢占、绝不改 viewport（spec section 十九）。
    if (GRecord.bActive && GRecord.OwnerAttemptId != CaptureAttemptId)
    {
        return Fail(
            TEXT("BENCHMARK_CAMERA_OWNED_BY_OTHER_ATTEMPT"),
            FString::Printf(
                TEXT("benchmark camera is owned by %s (no preemption)"),
                *GRecord.OwnerAttemptId),
            false, GRecord.OwnerAttemptId, CurrentOrEmpty,
            EmptyCameraState(), CurrentOrEmpty);
    }

    // 同一 attempt 的重新激活。
    if (GRecord.bActive)
    {
        if (GRecord.BenchmarkDefinitionId != BenchmarkDefinitionId)
        {
            return Fail(
                TEXT("BENCHMARK_CAMERA_ALREADY_ACTIVATED"),
                FString::Printf(
                    TEXT("attempt %s may not activate a different "
                         "benchmark definition"), *CaptureAttemptId),
                true, CaptureAttemptId, GRecord.PreviousViewportState,
                GRecord.TargetCameraState, CurrentOrEmpty);
        }

        // 三参数 lineage 绑定（spec 补丁 F）：同一 attempt 的重新
        // 激活必须 definitionId 与 cameraObjectPath 双匹配，任一
        // 不同 -> ALREADY_ACTIVATED，绝不解析 / 修改新相机。
        if (GRecord.CameraObjectPath != CameraObjectPath)
        {
            return Fail(
                TEXT("BENCHMARK_CAMERA_ALREADY_ACTIVATED"),
                FString::Printf(
                    TEXT("attempt %s is bound to camera %s and may not "
                         "re-activate with camera %s"), *CaptureAttemptId,
                    *GRecord.CameraObjectPath, *CameraObjectPath),
                true, CaptureAttemptId, GRecord.PreviousViewportState,
                GRecord.TargetCameraState, CurrentOrEmpty);
        }

        // 激活 viewport 身份门（spec 补丁 B/C）：active viewport
        // 已切换 -> fail closed，绝不把重试应用到新 viewport 上、
        // 绝不猜测哪个 viewport 是 TAAgent 所有的（用户切回后可
        // 重试，可恢复的 fail-closed）。
        if (GRecord.ActivatedViewportClient != ActiveClient)
        {
            return Fail(
                TEXT("BENCHMARK_VIEWPORT_IDENTITY_CHANGED"),
                TEXT("the active Level Editor viewport changed since "
                     "activation (identity gate); no setter, no "
                     "viewport modification - switch back and retry"),
                true, CaptureAttemptId, GRecord.PreviousViewportState,
                GRecord.TargetCameraState, CurrentOrEmpty);
        }

        // 幂等成功：就绪 + viewport 仍与目标 exact 相等 -> 成功且
        // 不再调用 setter（无任何 mutation）。
        if (GRecord.bReady && bViewportReadable
            && GRecord.TargetCameraState.Transform.Num() == 6
            && CurrentViewport.Fov == GRecord.TargetCameraState.Fov
            && CurrentViewport.Transform
                   == GRecord.TargetCameraState.Transform)
        {
            Result.bSuccess = true;
            Result.Status = TEXT("active");
            Result.Message = TEXT("");
            Result.ReasonCode = TEXT("");
            Result.bOwnedByThisAttempt = true;
            Result.OwnerAttemptId = CaptureAttemptId;
            Result.PreActivationViewport = GRecord.PreviousViewportState;
            Result.TargetCameraState = GRecord.TargetCameraState;
            Result.PostActivationViewport = CurrentViewport;
            Result.bViewportMatchesTarget = true;
            return Result;
        }

        // 漂移 / 失败后的重试：完整重新应用（Previous 绝不覆盖）。
    }

    // 解析相机（只读；exact identity，spec section 七）。
    UWorld* World = GEditor ? GEditor->GetEditorWorldContext(false).World()
                            : nullptr;
    ACameraActor* Camera =
        FindExplicitCameraActor(World, CameraObjectPath);
    if (!Camera)
    {
        return Fail(
            TEXT("BENCHMARK_CAMERA_NOT_FOUND"),
            FString::Printf(
                TEXT("benchmark camera %s cannot be resolved (exact "
                     "object/class identity only; no name search, no "
                     "viewport fallback)"), *CameraObjectPath),
            false, TEXT(""), CurrentOrEmpty, EmptyCameraState(),
            CurrentOrEmpty);
    }

    if (!bViewportReadable)
    {
        return Fail(
            TEXT("BENCHMARK_VIEWPORT_UNAVAILABLE"),
            TEXT("no usable active Level Editor viewport (perspective "
                 "view, no PIE, readable size required)"),
            false, TEXT(""), CurrentOrEmpty, EmptyCameraState(),
            CurrentOrEmpty);
    }

    // 首次激活：创建记录并一次性捕获 Previous viewport 状态
    // （重试绝不覆盖，spec section 十九）。同时绑定实际激活的
    // viewport client 身份指针（spec 补丁 B：运行时所有权证明，
    // 绝不进入 JSON / sidecar / benchmarkDefinitionId）。
    if (!GRecord.bActive)
    {
        GRecord = FActivationRecord();
        GRecord.bActive = true;
        GRecord.bReady = false;
        GRecord.OwnerAttemptId = CaptureAttemptId;
        GRecord.BenchmarkDefinitionId = BenchmarkDefinitionId;
        GRecord.CameraObjectPath = CameraObjectPath;
        GRecord.ActivatedViewportClient = ActiveClient;
        GRecord.PreviousViewportState = CurrentViewport;
    }

    FTABenchmarkCameraState Target;
    if (!ReadCameraActorState(Camera, Target))
    {
        return Fail(
            TEXT("BENCHMARK_CAMERA_NOT_FOUND"),
            FString::Printf(
                TEXT("benchmark camera %s has no readable camera "
                     "component"), *CameraObjectPath),
            true, CaptureAttemptId, GRecord.PreviousViewportState,
            EmptyCameraState(), CurrentOrEmpty);
    }
    GRecord.TargetCameraState = Target;

    // Viewport <- Camera（21.1 唯一的 UE mutation：激活 lifecycle）。
    // 只写在绑定的 viewport client 上：首次激活路径刚在记录里绑定
    // ActiveClient；同一 attempt 的重试路径已通过上面的身份门证明
    // GRecord.ActivatedViewportClient 仍是当前 active client。绝不
    // 写到未经验证身份的新 viewport 上。
    FTABenchmarkViewportState ApplyState = CurrentViewport;
    ApplyState.Transform = Target.Transform;
    ApplyState.Fov = Target.Fov;
    ApplyViewportState(GRecord.ActivatedViewportClient, ApplyState);

    // 读回证明（spec section 二十二）：重新读取并与目标 exact 比较。
    // 不一致 -> bSuccess=false + BENCHMARK_CAMERA_ACTIVATION_MISMATCH
    // （fail closed；Python 侧会再独立重推导）。
    FTABenchmarkViewportState PostViewport;
    if (!ReadActiveLevelEditorViewportState(PostViewport))
    {
        GRecord.bReady = false;
        return Fail(
            TEXT("BENCHMARK_CAMERA_ACTIVATION_MISMATCH"),
            TEXT("post-activation read-back unavailable (fail closed)"),
            true, CaptureAttemptId, GRecord.PreviousViewportState,
            Target, EmptyViewportState());
    }

    const bool bMatches =
        PostViewport.Fov == Target.Fov
        && PostViewport.Transform == Target.Transform;

    if (!bMatches)
    {
        GRecord.bReady = false;
        return Fail(
            TEXT("BENCHMARK_CAMERA_ACTIVATION_MISMATCH"),
            TEXT("post-activation read-back does not exact-equal the "
                 "target camera state (fail closed)"),
            true, CaptureAttemptId, GRecord.PreviousViewportState,
            Target, PostViewport);
    }

    GRecord.bReady = true;
    GRecord.ActivatedViewportState = PostViewport;

    Result.bSuccess = true;
    Result.Status = TEXT("active");
    Result.Message = TEXT("");
    Result.ReasonCode = TEXT("");
    Result.bOwnedByThisAttempt = true;
    Result.OwnerAttemptId = CaptureAttemptId;
    Result.PreActivationViewport = GRecord.PreviousViewportState;
    Result.TargetCameraState = Target;
    Result.PostActivationViewport = PostViewport;
    Result.bViewportMatchesTarget = true;
    return Result;
}

FTABenchmarkCameraStatus
UTABenchmarkCameraToolset::GetBenchmarkCameraStatus(
    const FString& CaptureAttemptId)
{
    using namespace TABenchmarkCameraPrivate;

    FTABenchmarkCameraStatus Result;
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
        Result.TargetCameraState = EmptyCameraState();
        Result.bViewportMatchesTarget = false;
        return Result;
    }

    // 已完成 lineage：restored；所有权记录已关闭。
    if (const FActivationRecord* Lineage =
            GCompletedLineages.Find(CaptureAttemptId))
    {
        Result.bSuccess = true;
        Result.Message = TEXT("");
        Result.BenchmarkDefinitionId = Lineage->BenchmarkDefinitionId;
        Result.CameraObjectPath = Lineage->CameraObjectPath;
        Result.Status = TEXT("restored");
        Result.bOwnedByThisAttempt = false;
        Result.OwnerAttemptId = Lineage->OwnerAttemptId;
        Result.CurrentViewportState = CurrentOrEmpty;
        Result.TargetCameraState = Lineage->TargetCameraState;
        Result.bViewportMatchesTarget =
            Lineage->TargetCameraState.Transform.Num() == 6
            && CurrentViewport.Fov == Lineage->TargetCameraState.Fov
            && CurrentViewport.Transform
                   == Lineage->TargetCameraState.Transform;
        return Result;
    }

    if (GRecord.bActive)
    {
        Result.bSuccess = true;
        Result.Message = TEXT("");
        Result.BenchmarkDefinitionId = GRecord.BenchmarkDefinitionId;
        Result.CameraObjectPath = GRecord.CameraObjectPath;
        Result.Status = GRecord.bReady ? TEXT("active") : TEXT("failed");
        Result.bOwnedByThisAttempt =
            GRecord.OwnerAttemptId == CaptureAttemptId;
        Result.OwnerAttemptId = GRecord.OwnerAttemptId;
        Result.CurrentViewportState = CurrentOrEmpty;
        Result.TargetCameraState = GRecord.TargetCameraState;
        Result.bViewportMatchesTarget =
            GRecord.TargetCameraState.Transform.Num() == 6
            && CurrentViewport.Fov == GRecord.TargetCameraState.Fov
            && CurrentViewport.Transform
                   == GRecord.TargetCameraState.Transform;
        return Result;
    }

    Result.bSuccess = true;
    Result.Message = TEXT("");
    Result.Status = TEXT("inactive");
    Result.bOwnedByThisAttempt = false;
    Result.CurrentViewportState = CurrentOrEmpty;
    Result.TargetCameraState = EmptyCameraState();
    Result.bViewportMatchesTarget = false;
    return Result;
}

FTABenchmarkCameraRestoreResult
UTABenchmarkCameraToolset::RestoreBenchmarkCamera(
    const FString& CaptureAttemptId)
{
    using namespace TABenchmarkCameraPrivate;

    FTABenchmarkCameraRestoreResult Result;
    Result.CaptureAttemptId = CaptureAttemptId;

    FTABenchmarkViewportState CurrentViewport;
    FLevelEditorViewportClient* CurrentClient = nullptr;
    const bool bViewportReadable =
        ReadActiveLevelEditorViewportState(CurrentViewport, &CurrentClient);
    const FTABenchmarkViewportState CurrentOrEmpty =
        bViewportReadable ? CurrentViewport : EmptyViewportState();

    if (!IsValidAttemptId(CaptureAttemptId))
    {
        Result.bSuccess = false;
        Result.Status = TEXT("failed");
        Result.ReasonCode = TEXT("CAPTURE_ATTEMPT_ID_INVALID");
        Result.Message = TEXT("strict attempt grammar violated");
        Result.PreviousViewportState = EmptyViewportState();
        Result.PostRestoreViewport = CurrentOrEmpty;
        Result.bViewportRestoredToPrevious = false;
        return Result;
    }

    // 已完成 lineage：幂等 noop（"restored"，bRestored=false，
    // 绝不重新激活已完成的 lineage，spec section 二十）。
    if (const FActivationRecord* Lineage =
            GCompletedLineages.Find(CaptureAttemptId))
    {
        Result.bSuccess = true;
        Result.Status = TEXT("restored");
        Result.Message = TEXT("");
        Result.ReasonCode = TEXT("");
        Result.bRestored = false;
        Result.PreviousViewportState = Lineage->PreviousViewportState;
        Result.PostRestoreViewport = CurrentOrEmpty;
        Result.bViewportRestoredToPrevious = false;
        Result.OwnerAttemptId = Lineage->OwnerAttemptId;
        return Result;
    }

    // 无记录：幂等 noop（"inactive"，零 mutation）。
    if (!GRecord.bActive)
    {
        Result.bSuccess = true;
        Result.Status = TEXT("inactive");
        Result.Message = TEXT("");
        Result.ReasonCode = TEXT("");
        Result.bRestored = false;
        Result.PreviousViewportState = EmptyViewportState();
        Result.PostRestoreViewport = CurrentOrEmpty;
        Result.bViewportRestoredToPrevious = false;
        Result.OwnerAttemptId = TEXT("");
        return Result;
    }

    // 非 owner：拒绝，绝不改 viewport（spec section 二十）。
    if (GRecord.OwnerAttemptId != CaptureAttemptId)
    {
        Result.bSuccess = false;
        Result.Status = TEXT("failed");
        Result.ReasonCode = TEXT("BENCHMARK_CAMERA_NOT_OWNER");
        Result.Message = FString::Printf(
            TEXT("attempt %s is not the owner of the active activation "
                 "record (no viewport change)"), *CaptureAttemptId);
        Result.bRestored = false;
        Result.PreviousViewportState = GRecord.PreviousViewportState;
        Result.PostRestoreViewport = CurrentOrEmpty;
        Result.bViewportRestoredToPrevious = false;
        Result.OwnerAttemptId = GRecord.OwnerAttemptId;
        return Result;
    }

    // 恢复身份门（spec 补丁 C/D）：owner 恢复必须先证明当前
    // active viewport client == 记录绑定的 client，否则绝不调用
    // setter、绝不修改任何 viewport，所有权保留（用户切回后可
    // 重试，可恢复的 fail-closed）。绝不猜测哪个 viewport 是
    // TAAgent 所有的。
    if (GRecord.ActivatedViewportClient != CurrentClient)
    {
        Result.bSuccess = false;
        Result.Status = TEXT("failed");
        Result.ReasonCode = TEXT("BENCHMARK_VIEWPORT_IDENTITY_CHANGED");
        Result.Message = TEXT("the active Level Editor viewport changed "
                              "since activation (identity gate); no "
                              "setter, no viewport modification - "
                              "switch back and retry");
        Result.bRestored = false;
        Result.PreviousViewportState = GRecord.PreviousViewportState;
        Result.PostRestoreViewport = CurrentOrEmpty;
        Result.bViewportRestoredToPrevious = false;
        Result.OwnerAttemptId = CaptureAttemptId;
        return Result;
    }

    // Owner 恢复：viewport 回到 Previous（恢复 lifecycle）。身份门
    // 已证明记录绑定的 client 仍是当前 active client，直接写它。
    const FTABenchmarkViewportState Previous =
        GRecord.PreviousViewportState;
    ApplyViewportState(GRecord.ActivatedViewportClient, Previous);

    // 读回证明：恢复后必须与 Previous exact 相等。
    FTABenchmarkViewportState PostRestore;
    if (!ReadActiveLevelEditorViewportState(PostRestore)
        || !ExactViewportStateEquals(PostRestore, Previous))
    {
        // 恢复读回失败：fail closed，所有权保留（owner 可重试）。
        Result.bSuccess = false;
        Result.Status = TEXT("failed");
        Result.ReasonCode = TEXT("BENCHMARK_CAMERA_RESTORE_MISMATCH");
        Result.Message = TEXT("post-restore read-back does not "
                              "exact-equal the saved previous viewport "
                              "state (fail closed)");
        Result.bRestored = false;
        Result.PreviousViewportState = Previous;
        Result.PostRestoreViewport = EmptyViewportState();
        Result.bViewportRestoredToPrevious = false;
        Result.OwnerAttemptId = CaptureAttemptId;
        return Result;
    }

    // 完成 lineage：归档记录并清除所有权。归档副本绝不携带运行时
    // viewport 指针（spec 补丁 B：身份证明只属于运行时记录，绝不
    // 进入任何持久化结构）。
    FActivationRecord LineageRecord = GRecord;
    LineageRecord.ActivatedViewportClient = nullptr;
    GCompletedLineages.Add(CaptureAttemptId, LineageRecord);
    GRecord = FActivationRecord();

    Result.bSuccess = true;
    Result.Status = TEXT("restored");
    Result.Message = TEXT("");
    Result.ReasonCode = TEXT("");
    Result.bRestored = true;
    Result.PreviousViewportState = Previous;
    Result.PostRestoreViewport = PostRestore;
    Result.bViewportRestoredToPrevious = true;
    Result.OwnerAttemptId = CaptureAttemptId;
    return Result;
}

void UTABenchmarkCameraToolset::ShutdownOwnedActivation()
{
    using namespace TABenchmarkCameraPrivate;

    if (!GRecord.bActive)
    {
        return;
    }

    // 仅当当前 viewport 仍与激活后的状态 exact 相等（用户没有移动
    // 相机）AND 当前 active viewport client 与记录绑定的 client 同
    // 一（spec 补丁 D：shutdown 使用与 restore 相同的身份门，绝不
    // 恢复另一个恰好状态相同的 viewport）时才 best-effort 恢复；
    // 否则绝不猜测、绝不覆盖用户自己的相机状态（spec section
    // 三十三 恢复契约）。
    FLevelEditorViewportClient* CurrentClient = nullptr;
    FTABenchmarkViewportState CurrentViewport;
    if (GRecord.bReady
        && ReadActiveLevelEditorViewportState(CurrentViewport,
                                              &CurrentClient)
        && GRecord.ActivatedViewportClient == CurrentClient
        && ExactViewportStateEquals(CurrentViewport,
                                    GRecord.ActivatedViewportState)
        && GRecord.PreviousViewportState.Transform.Num() == 6)
    {
        ApplyViewportState(GRecord.ActivatedViewportClient,
                           GRecord.PreviousViewportState);
    }

    // 无论是否恢复，记录都清除。
    GRecord = FActivationRecord();
}
