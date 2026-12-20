#pragma once

#include "Modules/ModuleManager.h"
#include "Templates/SharedPointer.h"

namespace UE::TAAgentTools
{
    class FTAToolsetNullableNumberConverter;
}

class FTAAgentToolsModule : public IModuleInterface
{
public:

    virtual void StartupModule() override;
    virtual void ShutdownModule() override;

private:

    // Registers the nullable-number JSON converter with the toolset
    // registry. Deferred to OnPostEngineInit when the registry
    // subsystem is not available yet at module startup.
    void RegisterNullableNumberConverter();

    TSharedPtr<UE::TAAgentTools::FTAToolsetNullableNumberConverter>
        NullableNumberConverter;

    bool bNullableNumberConverterRegistered = false;
};
