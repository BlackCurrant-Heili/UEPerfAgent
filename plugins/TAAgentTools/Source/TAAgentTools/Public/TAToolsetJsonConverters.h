// Copyright Epic Games, Inc. All Rights Reserved.

#pragma once

#include "ToolsetRegistry/ToolsetJsonConverter.h"

namespace UE::TAAgentTools
{
    /// Converts FTANullableFloat32 / FTANullableInt32 / FTANullableBoolean
    /// into JSON "number|null" / "integer|null" / "boolean|null" values.
    /// Unset values serialize as literal null (the key is always present).
    class FTAToolsetNullableNumberConverter
        : public UE::ToolsetRegistry::FToolsetJsonConverter
    {
    public:
        virtual FString GetName() const override;

        virtual bool CanConvertProperty(TNotNull<const FProperty*> Property) override;

        virtual TSharedPtr<FJsonObject> PropertyToJsonSchema(
            TNotNull<const FProperty*> Property) override;

        virtual TSharedPtr<FJsonValue> PropertyToDefault(
            TNotNull<const FProperty*> Property, const FString& DefaultString) override;

        virtual TSharedPtr<FJsonValue> PropertyToJsonData(
            TNotNull<FProperty*> Property, const void* Value) override;

        virtual bool JsonDataToProperty(
            const TSharedPtr<FJsonValue>& JsonValue, TNotNull<FProperty*> Property,
            void* OutValue, UObject* Outer) override;
    };
}
