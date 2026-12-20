// Copyright Epic Games, Inc. All Rights Reserved.

#include "TAToolsetJsonConverters.h"

#include "TASceneRenderToolset.h"

#include "Dom/JsonObject.h"
#include "Kismet/KismetSystemLibrary.h"

namespace
{
    const FStructProperty* AsNullableProperty(
        TNotNull<const FProperty*> Property)
    {
        const FStructProperty* StructProperty =
            CastField<FStructProperty>(Property);

        if (!StructProperty)
        {
            return nullptr;
        }

        const UStruct* Struct = StructProperty->Struct;

        if (Struct == FTANullableFloat32::StaticStruct() ||
            Struct == FTANullableInt32::StaticStruct() ||
            Struct == FTANullableBoolean::StaticStruct())
        {
            return StructProperty;
        }

        return nullptr;
    }


    TSharedPtr<FJsonObject> BuildNullableSchema(
        const UStruct* Struct)
    {
        TSharedPtr<FJsonObject> Schema =
            MakeShared<FJsonObject>();

        const TCHAR* ValueType = TEXT("number");

        if (Struct == FTANullableBoolean::StaticStruct())
        {
            ValueType = TEXT("boolean");
        }
        else if (Struct == FTANullableInt32::StaticStruct())
        {
            ValueType = TEXT("integer");
        }

        TArray<TSharedPtr<FJsonValue>> Types;

        Types.Add(
            MakeShared<FJsonValueString>(ValueType));

        Types.Add(
            MakeShared<FJsonValueString>(TEXT("null")));

        Schema->SetArrayField(
            TEXT("type"),
            Types
        );

        return Schema;
    }
}

namespace UE::TAAgentTools
{
    FString FTAToolsetNullableNumberConverter::GetName() const
    {
        static FString Name(TEXT("TANullableNumberConverter"));
        return Name;
    }


    bool FTAToolsetNullableNumberConverter::CanConvertProperty(
        TNotNull<const FProperty*> Property)
    {
        return AsNullableProperty(Property) != nullptr;
    }


    TSharedPtr<FJsonObject>
    FTAToolsetNullableNumberConverter::PropertyToJsonSchema(
        TNotNull<const FProperty*> Property)
    {
        const FStructProperty* StructProperty =
            AsNullableProperty(Property);

        check(StructProperty);

        return BuildNullableSchema(StructProperty->Struct);
    }


    TSharedPtr<FJsonValue>
    FTAToolsetNullableNumberConverter::PropertyToDefault(
        TNotNull<const FProperty*> Property,
        const FString& DefaultString)
    {
        // The default of a nullable value is null.
        return MakeShared<FJsonValueNull>();
    }


    TSharedPtr<FJsonValue>
    FTAToolsetNullableNumberConverter::PropertyToJsonData(
        TNotNull<FProperty*> Property,
        const void* Value)
    {
        const FStructProperty* StructProperty =
            AsNullableProperty(Property);

        check(StructProperty);

        const UStruct* Struct = StructProperty->Struct;

        if (Struct == FTANullableFloat32::StaticStruct())
        {
            const FTANullableFloat32* Nullable =
                static_cast<const FTANullableFloat32*>(Value);

            if (Nullable->bHasValue)
            {
                return MakeShared<FJsonValueNumber>(Nullable->Value);
            }
        }
        else if (Struct == FTANullableInt32::StaticStruct())
        {
            const FTANullableInt32* Nullable =
                static_cast<const FTANullableInt32*>(Value);

            if (Nullable->bHasValue)
            {
                return MakeShared<FJsonValueNumber>(Nullable->Value);
            }
        }
        else
        {
            const FTANullableBoolean* Nullable =
                static_cast<const FTANullableBoolean*>(Value);

            if (Nullable->bHasValue)
            {
                return MakeShared<FJsonValueBoolean>(Nullable->Value);
            }
        }

        return MakeShared<FJsonValueNull>();
    }


    bool FTAToolsetNullableNumberConverter::JsonDataToProperty(
        const TSharedPtr<FJsonValue>& JsonValue,
        TNotNull<FProperty*> Property,
        void* OutValue,
        UObject* Outer)
    {
        const FStructProperty* StructProperty =
            AsNullableProperty(Property);

        check(StructProperty);

        const UStruct* Struct = StructProperty->Struct;

        if (JsonValue->IsNull())
        {
            // Accepted: null clears the value.
            if (Struct == FTANullableFloat32::StaticStruct())
            {
                static_cast<FTANullableFloat32*>(OutValue)->bHasValue = false;
            }
            else if (Struct == FTANullableInt32::StaticStruct())
            {
                static_cast<FTANullableInt32*>(OutValue)->bHasValue = false;
            }
            else
            {
                static_cast<FTANullableBoolean*>(OutValue)->bHasValue = false;
            }

            return true;
        }

        if (Struct == FTANullableBoolean::StaticStruct())
        {
            if (JsonValue->Type == EJson::Boolean)
            {
                FTANullableBoolean* Nullable =
                    static_cast<FTANullableBoolean*>(OutValue);

                Nullable->bHasValue = true;
                Nullable->Value = JsonValue->AsBool();

                return true;
            }
        }
        else if (JsonValue->Type == EJson::Number)
        {
            if (Struct == FTANullableFloat32::StaticStruct())
            {
                FTANullableFloat32* Nullable =
                    static_cast<FTANullableFloat32*>(OutValue);

                Nullable->bHasValue = true;
                Nullable->Value =
                    static_cast<float>(JsonValue->AsNumber());

                return true;
            }

            FTANullableInt32* Nullable =
                static_cast<FTANullableInt32*>(OutValue);

            Nullable->bHasValue = true;
            Nullable->Value =
                static_cast<int32>(JsonValue->AsNumber());

            return true;
        }

        // Rejected: the JSON type does not fit this nullable property.
        UKismetSystemLibrary::RaiseScriptError(
            FString::Printf(
                TEXT(
                    "Invalid JSON value for nullable property %s"
                ),
                *Property->GetName()
            )
        );

        return false;
    }
}
