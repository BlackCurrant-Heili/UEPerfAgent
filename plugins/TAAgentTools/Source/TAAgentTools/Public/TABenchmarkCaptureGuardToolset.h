#pragma once

#include "CoreMinimal.h"
#include "ToolsetRegistry/ToolsetDefinition.h"
#include "TABenchmarkCameraToolset.h"
#include "TABenchmarkCaptureGuardToolset.generated.h"


// Stage 21.2 - Benchmark Capture Guard toolset（捕获窗口守卫）。
//
// 本工具集是纯观察者（pure observer，spec section 二十四）：零 setter、
// 零 viewport mutation、零 UE 状态修改。它用 FCoreDelegates::OnEndFrame
// 逐帧采样 Level Editor viewport，机器证明「一次 capture 窗口期间
// viewport 身份 / 视图状态 / 分辨率从未漂移」——证明对象是 21.1 激活
// 的固定 Benchmark Camera 状态。
//
// Begin 时绑定的初始状态（BoundViewportState）= 激活后的 viewport
// 状态（transform + fov + 分辨率），并绑定实际的 active viewport
// client 指针（与 21.1 相同的运行时身份纪律：身份指针只存在于 C++
// 运行时记录，绝不进入 JSON / sidecar / proof hash 之外的结构）。
//
// 逐帧检查（确定性优先级，first-violation-wins，永久 latch）：
//   0. viewport observability：每个 sample 必须完整读取 active
//      viewport（PIE / 无 active viewport / 非透视 /
//      Client->Viewport 不可用 / 尺寸无效）——任一不可读
//      -> BENCHMARK_CAPTURE_GUARD_VIEWPORT_UNAVAILABLE；
//   1. 身份：当前 active viewport client != Begin 绑定的 client
//      -> BENCHMARK_CAPTURE_VIEWPORT_IDENTITY_CHANGED；
//   2. 视图状态：transform（6 元素 exact）或 fov != 绑定初始状态
//      -> BENCHMARK_CAPTURE_VIEW_STATE_CHANGED；
//   3. 分辨率：width / height != 绑定初始状态
//      -> BENCHMARK_CAPTURE_VIEWPORT_RESOLUTION_CHANGED。
// 不可读的 frame 不再跳过检查：它仍计入 observation attempt 数
// （frameSampleCount +1），但会永久 latch
// BENCHMARK_CAPTURE_GUARD_VIEWPORT_UNAVAILABLE —— 该 capture window
// 不可 machine-prove。此处 bDriftObserved 解释为 guard-window
// violation latched（不仅限于几何意义的 movement）：capture window
// 内任何无法完整验证的 interval 都使 proof 失效。
// 一旦 latch，首个违规原因永久保持（即使 viewport 之后恢复可读且
// 完全回到 benchmark state，也不能恢复 proof）；采样计数继续累计。
//
// Owner End 在摘除 monitor 前执行一次 final synchronous observation
// （与逐帧检查共用同一 helper，不计入 FrameSampleCount）：捕获最后
// 一个 OnEndFrame sample 之后、End 之前发生的任何 viewport 变化 /
// 不可读（blind tail 防线）。frameSampleCount 专指 OnEndFrame
// samples；frameSampleCount < 1 -> BENCHMARK_CAPTURE_GUARD_NO_FRAME_
// SAMPLES 契约不变。
//
// 所有权契约（对齐 21.1，spec section 二十七）：
//   - 他人在持时 Begin -> BENCHMARK_CAPTURE_GUARD_OWNED_BY_OTHER_
//     ATTEMPT（绝不抢占）；
//   - 同一 attempt 重复 Begin：必须 benchmarkDefinitionId 与
//     cameraObjectPath 双匹配（三参数 lineage 绑定），任一不同 ->
//     BENCHMARK_CAPTURE_GUARD_ALREADY_ACTIVE（计数 / drift 绝不重置）；
//     双匹配 -> 幂等成功（纯观察者，无任何 mutation）；
//   - 已完成 lineage 的 attempt 永不重新 Begin（
//     BENCHMARK_CAPTURE_GUARD_ALREADY_ENDED）；
//   - End 仅限 owner；非 owner -> BENCHMARK_CAPTURE_GUARD_NOT_OWNER
//     且不摘除 monitor、不修改记录；
//   - 已结束 / 无记录的 End -> 幂等 noop（"ended" / "inactive"，
//     bEnded=false）；
//   - End 时 frameSampleCount < 1 -> bSuccess=false +
//     BENCHMARK_CAPTURE_GUARD_NO_FRAME_SAMPLES（fail closed：没有采样
//     就没有证明），lineage 仍终结归档。
//
// 本工具集绝不调用任何 capture 原语（RenderDoc / CSV / Insights /
// console），绝不修改 Camera Actor / level / world / scene。


// BeginBenchmarkCaptureGuard 结果（exact 12-key schema）。
// status: "active" | "failed"；成功时 reasonCode 为空。
USTRUCT(BlueprintType)
struct FTABenchmarkCaptureGuardBeginResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString CaptureAttemptId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString BenchmarkDefinitionId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString CameraObjectPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString Status;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bOwnedByThisAttempt = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString OwnerAttemptId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString ReasonCode;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FTABenchmarkViewportState BoundViewportState;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bFrameMonitorAttached = false;
};


// GetBenchmarkCaptureGuardStatus 结果（exact 16-key schema）。
// 纯查询：绝不激活 / 摘除 / 修改任何东西。
// status: "inactive" | "active" | "ended"。
// firstObservedEngineFrame / lastObservedEngineFrame：0 = 尚无采样。
USTRUCT(BlueprintType)
struct FTABenchmarkCaptureGuardStatus
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString CaptureAttemptId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString BenchmarkDefinitionId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString CameraObjectPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString Status;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bOwnedByThisAttempt = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString OwnerAttemptId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FTABenchmarkViewportState BoundViewportState;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FTABenchmarkViewportState CurrentViewportState;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int64 FrameSampleCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int64 FirstObservedEngineFrame = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int64 LastObservedEngineFrame = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bDriftObserved = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString DriftReasonCode;
};


// EndBenchmarkCaptureGuard 结果（exact 17-key schema）。
// status: "ended" | "failed" | "inactive"。
// bEnded：守卫 lifecycle 已走到终局（monitor 已摘除、lineage 已归档）。
// 零采样 End：bEnded=true 但 bSuccess=false +
// BENCHMARK_CAPTURE_GUARD_NO_FRAME_SAMPLES。
USTRUCT(BlueprintType)
struct FTABenchmarkCaptureGuardEndResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString CaptureAttemptId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString BenchmarkDefinitionId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString CameraObjectPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString Status;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString ReasonCode;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bEnded = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bOwnedByThisAttempt = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString OwnerAttemptId;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FTABenchmarkViewportState BoundViewportState;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int64 FrameSampleCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int64 FirstObservedEngineFrame = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int64 LastObservedEngineFrame = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bDriftObserved = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString DriftReasonCode;
};


UCLASS(BlueprintType, Hidden)
class TAAGENTTOOLS_API UTABenchmarkCaptureGuardToolset : public UToolsetDefinition
{
    GENERATED_BODY()

public:

    // LOCKED argument schema（spec section 二十六）：三个工具只接收
    //     Begin: {"captureAttemptId": "...",
    //             "benchmarkDefinitionId": "...",
    //             "cameraObjectPath": "..."}
    //     GetStatus / End: {"captureAttemptId": "..."}
    // 绝不接收 transform / FOV / 分辨率写入参数 —— 绑定初始状态只能
    // 由本工具从当前 viewport 只读读取。本工具集是纯观察者：任何路径
    // 都不调用 setter（与 21.1 的激活 / 恢复 lifecycle 不同）。
    //
    // Attempt id 契约：首字符 [A-Za-z0-9]，其余 [A-Za-z0-9._-]，
    // 总长 1..128 —— 与冻结的 16.1 契约一致。判定基于显式 ASCII
    // 区间（与 21.1 相同的权威），FChar::IsAlnum 的 Unicode 语义
    // 绝不作为本 grammar 的权威。非法 attempt id 返回 bSuccess=false
    // 且不产生任何副作用。

    UFUNCTION(BlueprintCallable, Category="TA Agent|Benchmark",
              meta=(AICallable))
    static FTABenchmarkCaptureGuardBeginResult BeginBenchmarkCaptureGuard(
        const FString& CaptureAttemptId,
        const FString& BenchmarkDefinitionId,
        const FString& CameraObjectPath);

    UFUNCTION(BlueprintCallable, Category="TA Agent|Benchmark",
              meta=(AICallable))
    static FTABenchmarkCaptureGuardStatus GetBenchmarkCaptureGuardStatus(
        const FString& CaptureAttemptId);

    UFUNCTION(BlueprintCallable, Category="TA Agent|Benchmark",
              meta=(AICallable))
    static FTABenchmarkCaptureGuardEndResult EndBenchmarkCaptureGuard(
        const FString& CaptureAttemptId);

    // Module shutdown cleanup：摘除 TAAgent 自己挂的 frame monitor
    // （绝不触碰其它 OnEndFrame 消费者），清除所有权记录。守卫是纯
    // 观察者，shutdown 零 viewport mutation。由
    // FTAAgentToolsModule::ShutdownModule() 在 registry unregister
    // 之前、Benchmark Camera 恢复之前调用（守卫监视窗口必须先于
    // 恢复结束）。
    static void ShutdownOwnedGuard();

private:

    // FCoreDelegates::OnEndFrame 逐帧入口（仅当 GRecord 持有 monitor
    // 时执行 observation attempt + 统一 violation 检查）。绝不在帧
    // 回调中做任何 mutation。
    static void GuardEngineEndFrame();
};
