#include "TAAgentTools.h"

#include "TABenchmarkCameraToolset.h"
#include "TABenchmarkCaptureGuardToolset.h"
#include "TARenderCaptureToolset.h"
#include "TARuntimeContextToolset.h"
#include "TASceneRenderToolset.h"
#include "TATimingCaptureToolset.h"
#include "TAToolsetJsonConverters.h"
#include "TAProfilingToolset.h"
#include "TAObjectAttributionToolset.h"

#include "ToolsetRegistry/UToolsetRegistry.h"
#include "ToolsetRegistry/ToolsetRegistrySubsystem.h"
#include "Misc/CoreDelegates.h"

#define LOCTEXT_NAMESPACE "FTAAgentToolsModule"

void FTAAgentToolsModule::StartupModule()
{
    if (UToolsetRegistry::IsAvailable())
    {
        // 原来的 RenderDoc Capture Toolset
        UToolsetRegistry::RegisterToolsetClass(
            UTARenderCaptureToolset::StaticClass()
        );

        // 新增 Scene Render Summary Toolset
        UToolsetRegistry::RegisterToolsetClass(
            UTASceneRenderToolset::StaticClass()
        );

        // 新增 Runtime Context Toolset（16.2.1.1，只读）
        UToolsetRegistry::RegisterToolsetClass(
            UTARuntimeContextToolset::StaticClass()
        );

        // 新增 Timing Capture Toolset（16.2.2.2a，CSV / Insights primitives）
        UToolsetRegistry::RegisterToolsetClass(
            UTATimingCaptureToolset::StaticClass()
        );

        // 新增 Benchmark Camera Toolset（21.1，fixed_camera 激活契约）
        UToolsetRegistry::RegisterToolsetClass(
            UTABenchmarkCameraToolset::StaticClass()
        );

        // 新增 Benchmark Capture Guard Toolset（21.2，捕获窗口守卫，
        // 纯观察者）
        UToolsetRegistry::RegisterToolsetClass(
            UTABenchmarkCaptureGuardToolset::StaticClass()
        );

        // 新增 Profiling Toolset（V2 Stage21.4A，viewport render state +
        // 临时 Realtime 切换 + GPU profiling 能力查询）
        UToolsetRegistry::RegisterToolsetClass(
            UTAProfilingToolset::StaticClass()
        );

        // 新增 Object Attribution Toolset（Stage22，只读 STRUCTURAL 映射：
        // Actor -> Component -> Mesh -> Material，不修改渲染/资产）
        UToolsetRegistry::RegisterToolsetClass(
            UTAObjectAttributionToolset::StaticClass()
        );
    }

    // FTANullable* structs need the custom converter registered
    // before the first toolset schema/result serialization.
    RegisterNullableNumberConverter();

    if (!bNullableNumberConverterRegistered)
    {
        // Registry subsystem not ready yet; defer to post-engine-init.
        FCoreDelegates::GetOnPostEngineInit().AddRaw(
            this,
            &FTAAgentToolsModule::RegisterNullableNumberConverter
        );
    }
}

void FTAAgentToolsModule::ShutdownModule()
{
    FCoreDelegates::GetOnPostEngineInit().RemoveAll(this);

    if (bNullableNumberConverterRegistered)
    {
        auto Subsystem = UToolsetRegistrySubsystem::Get();

        if (Subsystem.HasValue())
        {
            Subsystem.GetValue()->ToolsetRegistry.UnregisterConverter(
                NullableNumberConverter
            );
        }

        NullableNumberConverter.Reset();
        bNullableNumberConverterRegistered = false;
    }

    // 16.2.2.2a (spec section 二十三): best-effort stop of TAAgent-owned
    // captures before unregistering the toolset. External / pre-existing
    // captures are never touched.
    UTATimingCaptureToolset::ShutdownOwnedCaptures();

    // 21.2: detach the TAAgent-owned capture-window frame monitor and
    // clear the guard record BEFORE the camera restore below (the
    // guarded window must end before the viewport is mutated back).
    // Pure observer cleanup: zero viewport mutation.
    UTABenchmarkCaptureGuardToolset::ShutdownOwnedGuard();

    // 21.1: best-effort restore of a TAAgent-owned benchmark viewport
    // (only when the viewport still exactly equals the activated state;
    // the user's own camera state is never touched).
    UTABenchmarkCameraToolset::ShutdownOwnedActivation();

    if (UToolsetRegistry::IsAvailable())
    {
        // 新增的 Benchmark Capture Guard Toolset（21.2）
        UToolsetRegistry::UnregisterToolsetClass(
            UTABenchmarkCaptureGuardToolset::StaticClass()
        );

        // 新增的 Benchmark Camera Toolset（21.1）
        UToolsetRegistry::UnregisterToolsetClass(
            UTABenchmarkCameraToolset::StaticClass()
        );

        // 新增的 Timing Capture Toolset（16.2.2.2a）
        UToolsetRegistry::UnregisterToolsetClass(
            UTATimingCaptureToolset::StaticClass()
        );

        // 新增的 Scene Render Summary Toolset
        UToolsetRegistry::UnregisterToolsetClass(
            UTASceneRenderToolset::StaticClass()
        );

        // 新增的 Runtime Context Toolset（16.2.1.1，只读）
        UToolsetRegistry::UnregisterToolsetClass(
            UTARuntimeContextToolset::StaticClass()
        );

        // 原来的 RenderDoc Capture Toolset
        UToolsetRegistry::UnregisterToolsetClass(
            UTARenderCaptureToolset::StaticClass()
        );
    }
}

void FTAAgentToolsModule::RegisterNullableNumberConverter()
{
    if (bNullableNumberConverterRegistered)
    {
        return;
    }

    auto Subsystem = UToolsetRegistrySubsystem::Get();

    if (!Subsystem.HasValue())
    {
        return;
    }

    NullableNumberConverter =
        MakeShared<UE::TAAgentTools::FTAToolsetNullableNumberConverter>();

    Subsystem.GetValue()->ToolsetRegistry.RegisterConverter(
        NullableNumberConverter
    );

    bNullableNumberConverterRegistered = true;
}

#undef LOCTEXT_NAMESPACE

IMPLEMENT_MODULE(
    FTAAgentToolsModule,
    TAAgentTools
)
