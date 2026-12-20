#include "TAProfilingToolset.h"

#include "Editor.h"
#include "LevelEditorViewport.h"

#include "Engine/World.h"
#include "UObject/Package.h"

#include "RHI.h"
#include "ProfilingDebugging/TraceAuxiliary.h"
#include "Modules/ModuleManager.h"

namespace TAProfilingPrivate
{
    // 收集所有 perspective Level viewport client（只读）。
    static TArray<FLevelEditorViewportClient*> PerspectiveViewportClients()
    {
        TArray<FLevelEditorViewportClient*> Out;
        if (!GEditor)
        {
            return Out;
        }
        for (FLevelEditorViewportClient* Client :
                GEditor->GetLevelViewportClients())
        {
            if (Client && Client->IsPerspective())
            {
                Out.Add(Client);
            }
        }
        return Out;
    }

    static bool AnyRealtime(
        const TArray<FLevelEditorViewportClient*>& Clients)
    {
        for (FLevelEditorViewportClient* Client : Clients)
        {
            if (Client->IsRealtime())
            {
                return true;
            }
        }
        return false;
    }
}

FTAViewportRenderState UTAProfilingToolset::GetViewportRenderState()
{
    FTAViewportRenderState Result;

    if (!GEditor)
    {
        Result.Message = TEXT("GEditor is unavailable.");
        return Result;
    }

    const TArray<FLevelEditorViewportClient*> Clients =
        TAProfilingPrivate::PerspectiveViewportClients();
    Result.LevelViewportCount = Clients.Num();
    Result.bPerspectiveViewport = Clients.Num() > 0;
    Result.bRealtime = TAProfilingPrivate::AnyRealtime(Clients);

    UWorld* World = GEditor->GetEditorWorldContext(false).World();
    if (World && World->GetOutermost())
    {
        Result.WorldPackageName = World->GetOutermost()->GetName();
    }

    Result.bSuccess = true;
    Result.Message = TEXT("ok");
    return Result;
}

FTARealtimeSetResult UTAProfilingToolset::SetViewportRealtime(bool bRealtime)
{
    FTARealtimeSetResult Result;

    if (!GEditor)
    {
        Result.Message = TEXT("GEditor is unavailable.");
        return Result;
    }

    const TArray<FLevelEditorViewportClient*> Clients =
        TAProfilingPrivate::PerspectiveViewportClients();
    if (Clients.Num() == 0)
    {
        Result.Message = TEXT("no perspective level viewport.");
        return Result;
    }

    Result.bPreviousRealtime = TAProfilingPrivate::AnyRealtime(Clients);

    // 临时 Realtime 使用 override 栈（AddRealtimeOverride），非 SetRealtime
    // （后者设置持久 bIsRealtime，会被背景节流的 override 遮蔽）。
    static const FText OverrideName =
        FText::FromString(TEXT("TAAgentProfiling"));

    int32 Affected = 0;
    for (FLevelEditorViewportClient* Client : Clients)
    {
        if (bRealtime)
        {
            Client->AddRealtimeOverride(true, OverrideName);
        }
        else
        {
            Client->RemoveRealtimeOverride(OverrideName, false);
        }
        ++Affected;
    }
    Result.AffectedViewportCount = Affected;
    Result.bCurrentRealtime = TAProfilingPrivate::AnyRealtime(Clients);
    Result.bSuccess = true;
    Result.Message = TEXT("ok");
    return Result;
}

FTAGpuProfilingCapabilities
UTAProfilingToolset::GetGpuProfilingCapabilities()
{
    FTAGpuProfilingCapabilities Result;

#if CSV_PROFILER
    Result.bCsvProfilerAvailable = true;
#else
    Result.bCsvProfilerAvailable = false;
#endif

    // Unreal Insights trace auxiliary（引擎内建，非插件）。
    Result.bTraceAvailable = true;

    // GPU timer query 支持：本版本未直接探测，保守标记（D3D12 通常支持
    // timestamp query，但此工具集不依赖该能力）。
    Result.bGpuTimerQueryAvailable = false;

    // RenderDoc 插件是否加载（按模块名探测，不强依赖）。
    Result.bRenderDocPluginAvailable =
        FModuleManager::Get().IsModuleLoaded(TEXT("RenderDocPlugin"));

    Result.bSuccess = true;
    Result.Message = TEXT("ok");
    return Result;
}
