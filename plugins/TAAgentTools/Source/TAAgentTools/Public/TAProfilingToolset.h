#pragma once

#include "CoreMinimal.h"
#include "ToolsetRegistry/ToolsetDefinition.h"
#include "TAProfilingToolset.generated.h"


// 只读 viewport render state（V2 Stage21.4A profiling）。
USTRUCT(BlueprintType)
struct FTAViewportRenderState
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    int32 SchemaVersion = 1;

    // 是否至少一个 perspective Level viewport 处于 Realtime。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    bool bRealtime = false;

    // 是否至少一个 perspective Level viewport 可见。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    bool bPerspectiveViewport = false;

    // Level viewport client 总数。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    int32 LevelViewportCount = 0;

    // 当前 Editor world 的 package 名（"/Game/Levels/0828"）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    FString WorldPackageName;
};


// Realtime 切换结果（返回 previous 状态供调用方恢复）。
USTRUCT(BlueprintType)
struct FTARealtimeSetResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    int32 SchemaVersion = 1;

    // 切换前的 Realtime 状态（调用方据此恢复）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    bool bPreviousRealtime = false;

    // 切换后的 Realtime 状态（回读）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    bool bCurrentRealtime = false;

    // 本次切换实际影响到的 perspective viewport 数量。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    int32 AffectedViewportCount = 0;
};


// GPU profiling 能力查询（AVAILABLE / UNAVAILABLE / UNKNOWN）。
USTRUCT(BlueprintType)
struct FTAGpuProfilingCapabilities
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    int32 SchemaVersion = 1;

    // CSV profiler 是否可用（引擎编译能力守卫 CSV_PROFILER）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    bool bCsvProfilerAvailable = false;

    // Unreal Insights trace 是否可用（FTraceAuxiliary）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    bool bTraceAvailable = false;

    // GPU timer 查询是否可用（RHI 支持）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    bool bGpuTimerQueryAvailable = false;

    // RenderDoc 插件是否加载。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Profiling")
    bool bRenderDocPluginAvailable = false;
};


UCLASS(BlueprintType, Hidden)
class TAAGENTTOOLS_API UTAProfilingToolset : public UToolsetDefinition
{
    GENERATED_BODY()

public:

    // 只读读取当前 Level viewport 的 Realtime / 可见性 / world package。
    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|Profiling",
        meta=(AICallable)
    )
    static FTAViewportRenderState GetViewportRenderState();

    // 临时切换 Realtime（返回 previous 状态供调用方恢复）。
    // 属于临时编辑器状态修改，非完全无副作用：不修改 Actor/资产/关卡。
    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|Profiling",
        meta=(AICallable)
    )
    static FTARealtimeSetResult SetViewportRealtime(bool bRealtime);

    // 查询 GPU profiling 能力（CSV / Trace / GPU timer / RenderDoc）。
    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|Profiling",
        meta=(AICallable)
    )
    static FTAGpuProfilingCapabilities GetGpuProfilingCapabilities();
};
