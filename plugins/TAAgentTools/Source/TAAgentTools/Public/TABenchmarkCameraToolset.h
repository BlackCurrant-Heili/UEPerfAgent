#pragma once

#include "CoreMinimal.h"
#include "ToolsetRegistry/ToolsetDefinition.h"
#include "TABenchmarkCameraToolset.generated.h"


// Stage 21.1 - Benchmark Camera toolset（fixed_camera 激活契约）。
//
// 21.1 只做「Benchmark View 的定义 + 激活」：把当前 Level Editor
// viewport 的相机对齐到 Benchmark Camera Actor 的状态（只读 Camera
// Actor -> 写入 viewport，绝不反向写回）。不调用任何 capture 原语
// （RenderDoc / CSV / Insights / console），不修改 Camera Actor、
// 不修改 level / world / scene。
//
// Transform 契约（锁定，与冻结的 16.2.1 契约一致）：
//     Transform = [locationX, locationY, locationZ,
//                  rotationPitch, rotationYaw, rotationRoll]
// UE world 坐标（cm）、UE Rotator（度）。比较一律 canonical exact
// equality —— 第一个版本没有任何 epsilon。
//
// 目标相机状态（viewport 对齐目标；来自 Camera Actor 的只读读取）：
// 只有 transform + fov，没有 aspectRatio（aspect 由 Python 侧用
// registry 契约 + runtime context 校验）。
USTRUCT(BlueprintType)
struct FTABenchmarkCameraState
{
    GENERATED_BODY()

    // [locationX, locationY, locationZ, rotationPitch, rotationYaw,
    //  rotationRoll]；空数组 = 无目标的空表示。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    TArray<float> Transform;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    float Fov = 0.f;
};


// 编辑器 viewport 状态（transform + fov + 分辨率）。
// 空表示：Transform 空数组、Fov 0、Width/Height 0。
USTRUCT(BlueprintType)
struct FTABenchmarkViewportState
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    TArray<float> Transform;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    float Fov = 0.f;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int32 Width = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    int32 Height = 0;
};


// ActivateBenchmarkCamera 结果（exact 14-key schema，spec section 十七）。
// status: "active" | "failed"；成功时 reasonCode 为空。
USTRUCT(BlueprintType)
struct FTABenchmarkCameraActivationResult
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
    FTABenchmarkViewportState PreActivationViewport;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FTABenchmarkCameraState TargetCameraState;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FTABenchmarkViewportState PostActivationViewport;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bViewportMatchesTarget = false;
};


// GetBenchmarkCameraStatus 结果（exact 12-key schema，spec section
// 二十一）。纯查询：绝不激活 / 修复 / 恢复任何东西。
// status: "inactive" | "active" | "failed" | "restored"。
USTRUCT(BlueprintType)
struct FTABenchmarkCameraStatus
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
    FTABenchmarkViewportState CurrentViewportState;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FTABenchmarkCameraState TargetCameraState;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bViewportMatchesTarget = false;
};


// RestoreBenchmarkCamera 结果（exact 11-key schema，spec section 二十）。
// status: "restored" | "failed" | "inactive"。
USTRUCT(BlueprintType)
struct FTABenchmarkCameraRestoreResult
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
    FString Status;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString ReasonCode;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bRestored = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FTABenchmarkViewportState PreviousViewportState;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FTABenchmarkViewportState PostRestoreViewport;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    bool bViewportRestoredToPrevious = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Capture")
    FString OwnerAttemptId;
};


UCLASS(BlueprintType, Hidden)
class TAAGENTTOOLS_API UTABenchmarkCameraToolset : public UToolsetDefinition
{
    GENERATED_BODY()

public:

    // LOCKED argument schema（spec section 十四）：Activate 只接收
    //     {"captureAttemptId": "...",
    //      "benchmarkDefinitionId": "...",
    //      "cameraObjectPath": "..."}
    // 绝不接收 transform / FOV 写入参数 —— 目标状态只能由本工具从
    // Benchmark Camera Actor 只读读取（Viewport <- Camera，绝不
    // Camera <- Registry / 参数）。
    //
    // Attempt id 契约：首字符 [A-Za-z0-9]，其余 [A-Za-z0-9._-]，
    // 总长 1..128 —— 与冻结的 16.1 契约一致。判定基于显式 ASCII
    // 区间（'A'-'Z' / 'a'-'z' / '0'-'9'），FChar::IsAlnum 的
    // Unicode 语义绝不作为本 grammar 的权威（é / 中 / 全角数字１
    // 等一律拒绝）。非法 attempt id 返回 bSuccess=false 且不产生
    // 任何副作用。
    //
    // 所有权契约（spec sections 十九/二十）：
    //   - B 在 A 持有所有权时激活 -> BENCHMARK_CAMERA_OWNED_BY_OTHER_
    //     ATTEMPT（绝不抢占、绝不改 viewport）；
    //   - 同一 attempt 重新激活：必须 benchmarkDefinitionId 与
    //     cameraObjectPath 双匹配（三参数 lineage 绑定），任一
    //     不同 -> BENCHMARK_CAMERA_ALREADY_ACTIVATED，绝不解析 /
    //     修改新相机；
    //   - 同一 attempt 激活同一 benchmark（definition + camera
    //     全同）-> 幂等成功（就绪且 viewport 仍匹配目标时不再调用
    //     setter）；
    //   - 已完成 lineage 的 attempt 永不重新激活；
    //   - Restore 仅限 owner；非 owner 返回 BENCHMARK_CAMERA_NOT_
    //     OWNER 且不改 viewport；
    //   - 已恢复 / 无记录的 Restore -> 幂等 noop（"restored" /
    //     "inactive"，bRestored=false）。
    //
    // 激活 viewport 身份契约（spec 补丁 B/C/D）：首次激活把实际
    // 激活的 FLevelEditorViewportClient 身份绑定进运行时所有权
    // 记录（绝不进入 JSON / sidecar / benchmarkDefinitionId）。
    // 同一 attempt 的重试与 owner Restore 都要求当前 active
    // viewport client == 记录绑定的 client；一旦切换 ->
    // BENCHMARK_VIEWPORT_IDENTITY_CHANGED（fail closed：不调用
    // setter、不修改任何 viewport、所有权保留；用户切回后可重试，
    // 可恢复）。绝不猜测哪个 viewport 是 TAAgent 所有的，绝不把
    // PreviousViewportState 应用到任意当前 active viewport。
    //
    // 读回证明（spec section 二十二）：激活成功后本工具重新读取
    // viewport 并与目标 exact 比较；不一致则 bSuccess=false +
    // BENCHMARK_CAMERA_ACTIVATION_MISMATCH（fail closed）。Python
    // 侧永远不单独信任本结果中的 bViewportMatchesTarget。
    //
    // 21.1 副作用清单：仅允许的 UE mutation = 编辑器 viewport 相机
    // 状态（激活 = 1 个 mutation lifecycle，恢复 = 1 个 lifecycle）。
    // Camera Actor / scene / world 一律只读。

    UFUNCTION(BlueprintCallable, Category="TA Agent|Benchmark",
              meta=(AICallable))
    static FTABenchmarkCameraActivationResult ActivateBenchmarkCamera(
        const FString& CaptureAttemptId,
        const FString& BenchmarkDefinitionId,
        const FString& CameraObjectPath);

    UFUNCTION(BlueprintCallable, Category="TA Agent|Benchmark",
              meta=(AICallable))
    static FTABenchmarkCameraStatus GetBenchmarkCameraStatus(
        const FString& CaptureAttemptId);

    UFUNCTION(BlueprintCallable, Category="TA Agent|Benchmark",
              meta=(AICallable))
    static FTABenchmarkCameraRestoreResult RestoreBenchmarkCamera(
        const FString& CaptureAttemptId);

    // Module shutdown cleanup：仅当当前 viewport 仍与激活后的状态
    // exact 相等（用户没有移动相机）AND 当前 active viewport client
    // 与记录绑定的 client 同一（与 Restore 相同的身份门 —— 绝不
    // 恢复另一个恰好状态相同的 viewport）时才 best-effort 恢复 ——
    // 用户自己的相机状态绝不猜测、绝不覆盖。无论是否恢复，记录都
    // 清除。由 FTAAgentToolsModule::ShutdownModule() 在 registry
    // unregister 之前调用。
    static void ShutdownOwnedActivation();
};
