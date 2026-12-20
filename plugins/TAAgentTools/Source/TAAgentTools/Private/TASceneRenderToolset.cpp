#include "TASceneRenderToolset.h"

#include "Editor.h"
#include "Editor/EditorEngine.h"
#include "Subsystems/EditorActorSubsystem.h"

#include "Engine/World.h"
#include "EngineUtils.h"
#include "Engine/Engine.h"
#include "Engine/StaticMesh.h"
#include "Engine/EngineTypes.h"

#include "Components/StaticMeshComponent.h"
#include "Components/InstancedStaticMeshComponent.h"
#include "Components/HierarchicalInstancedStaticMeshComponent.h"
#include "Components/PrimitiveComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Camera/CameraComponent.h"
#include "Components/LightComponentBase.h"
#include "Components/LightComponent.h"
#include "Components/LocalLightComponent.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/PointLightComponent.h"
#include "Components/SpotLightComponent.h"
#include "Components/RectLightComponent.h"

#include "Materials/MaterialInterface.h"
#include "Materials/MaterialInstance.h"
#include "Materials/Material.h"
#include "MaterialDomain.h"
#include "MaterialShared.h"

#include "Engine/Texture.h"
#include "Engine/Texture2D.h"
#include "Engine/TextureDefines.h"
#include "Engine/PostProcessVolume.h"
#include "Engine/BlendableInterface.h"
#include "UnrealEngine.h"

#include "RHIStrings.h"

#include "PCGComponent.h"

#include "DynamicRHI.h"
#include "HAL/IConsoleManager.h"
#include "UnrealClient.h"
#include "RHI.h"

namespace TASceneRenderSummaryPrivate
{
    static int32 GetCVarInt(const TCHAR* Name)
    {
        if (IConsoleVariable* CVar =
                IConsoleManager::Get().FindConsoleVariable(Name))
        {
            return CVar->GetInt();
        }

        return -1;
    }


    static FString GetDynamicGIMethodName(int32 Value)
    {
        switch (Value)
        {
        case 0:
            return TEXT("None");

        case 1:
            return TEXT("Lumen");

        case 2:
            return TEXT("ScreenSpace");

        case 3:
            return TEXT("Plugin");

        default:
            return TEXT("Unknown");
        }
    }


    static FString GetReflectionMethodName(int32 Value)
    {
        switch (Value)
        {
        case 0:
            return TEXT("None");

        case 1:
            return TEXT("Lumen");

        case 2:
            return TEXT("ScreenSpace");

        default:
            return TEXT("Unknown");
        }
    }
}

namespace TASelectedActorPrivate
{
    static constexpr int32 MaxSelectedActors = 10;
    static constexpr int32 MaxMeshComponentsPerActor = 32;
    static constexpr int32 MaxMaterialsPerComponent = 16;

    static bool IsPCGProceduralISMComponent(const UStaticMeshComponent* Component)
    {
        if (!Component || !Component->GetClass())
        {
            return false;
        }

        return Component->GetClass()->GetName() == TEXT("PCGProceduralISMComponent");
    }


    static int32 GetPCGProceduralInstanceCount(
        UObject* Component)
    {
        if (!Component)
        {
            return 0;
        }

        UFunction* Function =
            Component->FindFunction(
                TEXT("GetNumInstances")
            );

        if (!Function)
        {
            return 0;
        }

        struct FGetNumInstancesParams
        {
            int32 ReturnValue = 0;
        };

        FGetNumInstancesParams Params;

        Component->ProcessEvent(
            Function,
            &Params
        );

        return Params.ReturnValue;
    }

    static FString MobilityToString(EComponentMobility::Type Mobility)
    {
        switch (Mobility)
        {
        case EComponentMobility::Static:
            return TEXT("Static");

        case EComponentMobility::Stationary:
            return TEXT("Stationary");

        case EComponentMobility::Movable:
            return TEXT("Movable");

        default:
            return TEXT("Unknown");
        }
    }


    static FVector UUToMeters(const FVector& Value)
    {
        // Unreal world unit = centimeter.
        return Value * 0.01;
    }


    static FVector UUToKilometers(const FVector& Value)
    {
        // centimeters -> kilometers
        return Value * 0.00001;
    }


    static float UUToMeters(float Value)
    {
        return Value * 0.01f;
    }
}

namespace TAMaterialPrivate
{
    // Shared by GetSelectedActorRenderInfo() and
    // GetMaterialRenderInfo() so both tools report the same
    // BlendMode / Masked / TwoSided / WPO values.

    static FString GetBlendModeString(EBlendMode BlendMode)
    {
        switch (BlendMode)
        {
        case BLEND_Opaque:
            return TEXT("Opaque");

        case BLEND_Masked:
            return TEXT("Masked");

        case BLEND_Translucent:
            return TEXT("Translucent");

        case BLEND_Additive:
            return TEXT("Additive");

        case BLEND_Modulate:
            return TEXT("Modulate");

        case BLEND_AlphaComposite:
            return TEXT("AlphaComposite");

        case BLEND_AlphaHoldout:
            return TEXT("AlphaHoldout");

        case BLEND_TranslucentColoredTransmittance:
            return TEXT("TranslucentColoredTransmittance");

        default:
            return FString::Printf(
                TEXT("Unknown(%d)"),
                static_cast<int32>(BlendMode)
            );
        }
    }


    struct FTAMaterialFeatureFlags
    {
        bool Masked = false;
        bool TwoSided = false;
        bool UsesWorldPositionOffset = false;
    };


    static FTAMaterialFeatureFlags GetMaterialFeatureFlags(
        const UMaterialInterface* Material)
    {
        FTAMaterialFeatureFlags Flags;

        if (!IsValid(Material))
        {
            return Flags;
        }

        const EBlendMode BlendMode =
            Material->GetBlendMode();

        // Masked is derived from the effective BlendMode only:
        // (BlendMode == BLEND_Masked). We intentionally do NOT use
        // UMaterial::IsMasked() here, which additionally reports true
        // for translucent materials configured to cast dynamic
        // shadows as masked.
        Flags.Masked = (BlendMode == BLEND_Masked);

        Flags.TwoSided = Material->IsTwoSided();

        Flags.UsesWorldPositionOffset =
            Material
                ->IsUsingWorldPositionOffset_Concurrent(
                    GMaxRHIShaderPlatform
                );

        return Flags;
    }


    static constexpr int32 MaxParentChainDepth = 16;


    // Ancestor material paths: immediate parent first, base UMaterial
    // last. Empty when the material is not a UMaterialInstance.
    // Cycle-safe. Sets bDepthLimitReached when the chain was
    // truncated at MaxParentChainDepth.
    static void BuildMaterialParentChain(
        const UMaterialInterface* Material,
        TArray<FString>& OutChain,
        bool& bDepthLimitReached)
    {
        OutChain.Reset();
        bDepthLimitReached = false;

        if (!IsValid(Material))
        {
            return;
        }

        TSet<const UMaterialInterface*> Visited;

        const UMaterialInterface* Current = Material;

        while (const UMaterialInstance* Instance =
                   Cast<UMaterialInstance>(Current))
        {
            const UMaterialInterface* Parent =
                Instance->Parent;

            if (!Parent)
            {
                break;
            }

            if (Visited.Contains(Parent))
            {
                // Cyclic parent chain: stop.
                break;
            }

            Visited.Add(Parent);

            if (OutChain.Num() >= MaxParentChainDepth)
            {
                bDepthLimitReached = true;
                break;
            }

            OutChain.Add(Parent->GetPathName());

            Current = Parent;
        }
    }
}

FTASceneRenderSummary
UTASceneRenderToolset::GetSceneRenderSummary()
{
    FTASceneRenderSummary Result;

    // --------------------------------------------------
    // Editor / World
    // --------------------------------------------------

    if (!GEditor)
    {
        Result.Message = TEXT("GEditor is unavailable.");
        return Result;
    }

    UWorld* World = GEditor->GetEditorWorldContext(false).World();

    if (!World)
    {
        Result.Message = TEXT("Editor World is unavailable.");
        return Result;
    }

    Result.WorldName = World->GetName();

    if (World->GetPackage())
    {
        Result.LevelPackage =
            World->GetPackage()->GetName();
    }


    // --------------------------------------------------
    // Viewport
    // --------------------------------------------------

    if (FViewport* Viewport = GEditor->GetActiveViewport())
    {
        const FIntPoint Size = Viewport->GetSizeXY();

        Result.ViewportWidth = Size.X;
        Result.ViewportHeight = Size.Y;
    }


    // --------------------------------------------------
    // RHI / Shader Platform
    // --------------------------------------------------

    if (GDynamicRHI)
    {
        Result.RHI = GDynamicRHI->GetName();
    }
    else
    {
        Result.RHI = TEXT("Unknown");
    }

    Result.ShaderPlatform =
        GEditor->GetActiveShaderPlatformFriendlyName().ToString();


    // --------------------------------------------------
    // Renderer feature CVars
    // --------------------------------------------------

    using namespace TASceneRenderSummaryPrivate;

    Result.Renderer.NaniteCVar =
        GetCVarInt(TEXT("r.Nanite"));

    Result.Renderer.VirtualShadowMapsCVar =
        GetCVarInt(TEXT("r.Shadow.Virtual.Enable"));

    Result.Renderer.DynamicGIMethodCVar =
        GetCVarInt(TEXT("r.DynamicGlobalIlluminationMethod"));

    Result.Renderer.ReflectionMethodCVar =
        GetCVarInt(TEXT("r.ReflectionMethod"));


    Result.Renderer.bNaniteEnabled =
        Result.Renderer.NaniteCVar > 0;

    Result.Renderer.bVirtualShadowMapsEnabled =
        Result.Renderer.VirtualShadowMapsCVar > 0;

    Result.Renderer.bLumenGIConfigured =
        Result.Renderer.DynamicGIMethodCVar == 1;

    Result.Renderer.bLumenReflectionsConfigured =
        Result.Renderer.ReflectionMethodCVar == 1;


    Result.Renderer.DynamicGIMethod =
        GetDynamicGIMethodName(
            Result.Renderer.DynamicGIMethodCVar);

    Result.Renderer.ReflectionMethod =
        GetReflectionMethodName(
            Result.Renderer.ReflectionMethodCVar);


    // --------------------------------------------------
    // Scene traversal
    // --------------------------------------------------

    for (TActorIterator<AActor> It(World); It; ++It)
    {
        AActor* Actor = *It;

        if (!IsValid(Actor) || Actor->IsTemplate())
        {
            continue;
        }

        ++Result.Scene.LoadedActorCount;


        TInlineComponentArray<UActorComponent*> Components;
        Actor->GetComponents(Components);


        for (UActorComponent* Component : Components)
        {
            if (!IsValid(Component))
            {
                continue;
            }


            // ------------------------------------------
            // Static Mesh / ISM / HISM
            //
            // HISM derives from ISM.
            // Therefore HISM MUST be checked first,
            // otherwise it would be counted as ISM.
            // ------------------------------------------

            if (UStaticMeshComponent* StaticMeshComponent = Cast<UStaticMeshComponent>(Component))
            {
                if (TASelectedActorPrivate::IsPCGProceduralISMComponent(
                        StaticMeshComponent))
                {
                    ++Result.Scene.PCGProceduralISMComponentCount;

                    Result.Scene.GPUProceduralInstanceCount +=
                        static_cast<int64>(
                            TASelectedActorPrivate::GetPCGProceduralInstanceCount(
                                StaticMeshComponent
                            )
                        );

                    continue;
                }
            }



            // --------------------------------------------------
            // HISM
            // --------------------------------------------------

            if (UHierarchicalInstancedStaticMeshComponent* HISM =
                    Cast<UHierarchicalInstancedStaticMeshComponent>(Component))
            {
                ++Result.Scene.HISMComponentCount;

                Result.Scene.LogicalInstanceCount +=
                    static_cast<int64>(
                        HISM->GetInstanceCount()
                    );

                Result.Scene.RenderInstanceCount +=
                    static_cast<int64>(
                        HISM->GetNumRenderInstances()
                    );

                continue;
            }


            // --------------------------------------------------
            // ISM
            // --------------------------------------------------

            if (UInstancedStaticMeshComponent* ISM =
                    Cast<UInstancedStaticMeshComponent>(Component))
            {
                ++Result.Scene.ISMComponentCount;

                Result.Scene.LogicalInstanceCount +=
                    static_cast<int64>(
                        ISM->GetInstanceCount()
                    );

                Result.Scene.RenderInstanceCount +=
                    static_cast<int64>(
                        ISM->GetNumRenderInstances()
                    );

                continue;
            }


            // --------------------------------------------------
            // Regular Static Mesh
            // --------------------------------------------------

            if (Cast<UStaticMeshComponent>(Component))
            {
                ++Result.Scene.RegularStaticMeshComponentCount;
                continue;
            }


            // ------------------------------------------
            // Lights
            // ------------------------------------------

            if (ULightComponentBase* Light =
                    Cast<ULightComponentBase>(Component))
            {
                ++Result.Scene.LightComponentCount;

                if (Light->CastShadows && Light->bAffectsWorld)
                {
                    ++Result.Scene.ShadowCastingLightComponentCount;
                }

                continue;
            }


            // ------------------------------------------
            // PCG
            // ------------------------------------------

            if (UPCGComponent* PCG =
                    Cast<UPCGComponent>(Component))
            {
                ++Result.Scene.PCGComponentCount;

                if (PCG->bGenerated)
                {
                    ++Result.Scene.GeneratedPCGComponentCount;
                }

                continue;
            }
        }
    }


    // --------------------------------------------------
    // Success
    // --------------------------------------------------

    Result.bSuccess = true;
    Result.Message =
        TEXT("Scene render summary collected successfully.");

    return Result;
}

FTASelectedActorRenderResult
UTASceneRenderToolset::GetSelectedActorRenderInfo()
{
    using namespace TASelectedActorPrivate;

    FTASelectedActorRenderResult Result;


    // --------------------------------------------------
    // Editor
    // --------------------------------------------------

    if (!GEditor)
    {
        Result.Message = TEXT("GEditor is unavailable.");
        return Result;
    }


    UEditorActorSubsystem* ActorSubsystem =
        GEditor->GetEditorSubsystem<UEditorActorSubsystem>();

    if (!ActorSubsystem)
    {
        Result.Message =
            TEXT("UEditorActorSubsystem is unavailable.");

        return Result;
    }


    // --------------------------------------------------
    // Selected Actors
    // --------------------------------------------------

    const TArray<AActor*> SelectedActors =
        ActorSubsystem->GetSelectedLevelActors();

    Result.SelectedActorCount = SelectedActors.Num();


    if (SelectedActors.IsEmpty())
    {
        Result.bSuccess = true;
        Result.Message =
            TEXT("No level Actors are currently selected.");

        return Result;
    }


    const int32 ActorCountToProcess =
        FMath::Min(
            SelectedActors.Num(),
            MaxSelectedActors
        );

    Result.bActorsTruncated =
        SelectedActors.Num() > MaxSelectedActors;


    // --------------------------------------------------
    // Actors
    // --------------------------------------------------

    for (int32 ActorIndex = 0;
         ActorIndex < ActorCountToProcess;
         ++ActorIndex)
    {
        AActor* Actor = SelectedActors[ActorIndex];

        if (!IsValid(Actor))
        {
            continue;
        }


        FTAActorRenderInfo ActorInfo;

        ActorInfo.ActorLabel = Actor->GetActorLabel();
        ActorInfo.ActorName = Actor->GetName();
        ActorInfo.ActorPath = Actor->GetPathName();

        if (Actor->GetClass())
        {
            ActorInfo.ActorClass =
                Actor->GetClass()->GetPathName();
        }


        ActorInfo.LocationUU =
            Actor->GetActorLocation();

        ActorInfo.Rotation =
            Actor->GetActorRotation();

        ActorInfo.Scale =
            Actor->GetActorScale3D();


        // --------------------------------------------------
        // Actor world-space bounds
        // --------------------------------------------------



        // --------------------------------------------------
        // Static Mesh Components
        // --------------------------------------------------
        FBox ActorRenderBounds(EForceInit::ForceInit);
        bool bHasActorRenderBounds = false;

        TInlineComponentArray<UStaticMeshComponent*> MeshComponents;

        Actor->GetComponents(
            MeshComponents,
            false
        );


        ActorInfo.StaticMeshComponentCount =
            MeshComponents.Num();


        const int32 ComponentCountToProcess =
            FMath::Min(
                MeshComponents.Num(),
                MaxMeshComponentsPerActor
            );


        ActorInfo.bMeshComponentsTruncated =
            MeshComponents.Num() >
            MaxMeshComponentsPerActor;


        for (int32 ComponentIndex = 0;
             ComponentIndex < ComponentCountToProcess;
             ++ComponentIndex)
        {
            UStaticMeshComponent* MeshComponent =
                MeshComponents[ComponentIndex];

            if (!IsValid(MeshComponent))
            {
                continue;
            }


            FTAStaticMeshComponentRenderInfo ComponentInfo;


            // --------------------------------------------------
            // Basic component information
            // --------------------------------------------------

            ComponentInfo.ComponentName =
                MeshComponent->GetName();

            ComponentInfo.ComponentClass =
                MeshComponent->GetClass()
                    ? MeshComponent->GetClass()->GetPathName()
                    : TEXT("");


            if (IsPCGProceduralISMComponent(MeshComponent))
            {
                ComponentInfo.ComponentType =
                    TEXT("PCGProceduralISM");

                ComponentInfo.bGPUProceduralISM = true;
            }
            else if (
                Cast<UHierarchicalInstancedStaticMeshComponent>(
                    MeshComponent))
            {
                ComponentInfo.ComponentType =
                    TEXT("HISM");
            }
            else if (
                Cast<UInstancedStaticMeshComponent>(
                    MeshComponent))
            {
                ComponentInfo.ComponentType =
                    TEXT("ISM");
            }
            else
            {
                ComponentInfo.ComponentType =
                    TEXT("StaticMesh");
            }


            ComponentInfo.Mobility =
                MobilityToString(
                    MeshComponent->GetMobility()
                );

            ComponentInfo.bVisible =
                MeshComponent->IsVisible();

            ComponentInfo.bRegistered =
                MeshComponent->IsRegistered();

            ComponentInfo.bCastShadow =
                MeshComponent->CastShadow;

            ComponentInfo.bNeverDistanceCull =
                MeshComponent->bNeverDistanceCull;


            // --------------------------------------------------
            // Cull distances
            // --------------------------------------------------

            ComponentInfo.MinDrawDistanceUU =
                MeshComponent->MinDrawDistance;

            ComponentInfo.MinDrawDistanceMeters =
                UUToMeters(
                    MeshComponent->MinDrawDistance
                );


            ComponentInfo.DesiredMaxDrawDistanceUU =
                MeshComponent->LDMaxDrawDistance;

            ComponentInfo.DesiredMaxDrawDistanceMeters =
                UUToMeters(
                    MeshComponent->LDMaxDrawDistance
                );


            ComponentInfo.CurrentMaxDrawDistanceUU =
                MeshComponent->CachedMaxDrawDistance;

            ComponentInfo.CurrentMaxDrawDistanceMeters =
                UUToMeters(
                    MeshComponent->CachedMaxDrawDistance
                );


            // --------------------------------------------------
            // Component world-space bounds
            // --------------------------------------------------

            const FBoxSphereBounds& Bounds =
                MeshComponent->GetBounds();

            const FVector BoundsSizeUU =
                Bounds.BoxExtent * 2.0;

            ActorRenderBounds += Bounds.GetBox();
            bHasActorRenderBounds = true;

            ComponentInfo.BoundsOriginUU =
                Bounds.Origin;

            ComponentInfo.BoundsSizeUU =
                BoundsSizeUU;

            ComponentInfo.BoundsSizeMeters =
                UUToMeters(BoundsSizeUU);

            ComponentInfo.BoundsSizeKilometers =
                UUToKilometers(BoundsSizeUU);


            // --------------------------------------------------
            // Static Mesh asset
            // --------------------------------------------------

            UStaticMesh* StaticMesh =
                MeshComponent->GetStaticMesh();

            if (IsValid(StaticMesh))
            {
                ComponentInfo.MeshName =
                    StaticMesh->GetName();

                ComponentInfo.MeshPath =
                    StaticMesh->GetPathName();


                // -----------------------------
                // LODs
                // -----------------------------

                ComponentInfo.LODCount =
                    StaticMesh->GetNumLODs();

                ComponentInfo.LODs.Reserve(
                    ComponentInfo.LODCount
                );


                for (int32 LODIndex = 0;
                     LODIndex < ComponentInfo.LODCount;
                     ++LODIndex)
                {
                    FTALODTriangleInfo LODInfo;

                    LODInfo.LODIndex = LODIndex;

                    LODInfo.TriangleCount =
                        StaticMesh->GetNumTriangles(
                            LODIndex
                        );

                    ComponentInfo.LODs.Add(
                        LODInfo
                    );
                }


                // -----------------------------
                // Nanite
                // -----------------------------

                // This is asset configuration,
                // NOT proof of frame-level usage.
                ComponentInfo.bNaniteConfigured = StaticMesh->IsNaniteEnabled();

                ComponentInfo.bHasValidNaniteData =
                    StaticMesh->HasValidNaniteData();


                if (ComponentInfo.bHasValidNaniteData)
                {
                    ComponentInfo.NaniteTriangleCount =
                        StaticMesh->GetNumNaniteTriangles();
                }
            }


            // Component-side Nanite overrides.
            ComponentInfo.bForceDisableNanite =
                MeshComponent->bForceDisableNanite;

            ComponentInfo.bDisallowNanite =
                MeshComponent->bDisallowNanite;


            // --------------------------------------------------
            // ISM / HISM instance counts
            // --------------------------------------------------

            if (IsPCGProceduralISMComponent(MeshComponent))
            {
                ComponentInfo.bGPUProceduralISM = true;

                ComponentInfo.ProceduralInstanceCount =
                    GetPCGProceduralInstanceCount(
                        MeshComponent
                    );
            }
            else if (
                UInstancedStaticMeshComponent* ISM =
                    Cast<UInstancedStaticMeshComponent>(
                        MeshComponent))
            {
                ComponentInfo.LogicalInstanceCount =
                    ISM->GetInstanceCount();

                ComponentInfo.RenderInstanceCount =
                    ISM->GetNumRenderInstances();
            }

            // --------------------------------------------------
            // Materials
            // --------------------------------------------------

            const int32 MaterialCount =
                MeshComponent->GetNumMaterials();

            const int32 MaterialsToProcess =
                FMath::Min(
                    MaterialCount,
                    MaxMaterialsPerComponent
                );

            ComponentInfo.bMaterialsTruncated =
                MaterialCount >
                MaxMaterialsPerComponent;


            for (int32 MaterialIndex = 0;
                 MaterialIndex < MaterialsToProcess;
                 ++MaterialIndex)
            {
                UMaterialInterface* Material =
                    MeshComponent->GetMaterial(
                        MaterialIndex
                    );

                FTAMaterialRenderInfo MaterialInfo;

                MaterialInfo.SlotIndex =
                    MaterialIndex;


                if (IsValid(Material))
                {
                    MaterialInfo.MaterialName =
                        Material->GetName();

                    MaterialInfo.MaterialPath =
                        Material->GetPathName();

                    MaterialInfo.BlendMode =
                        TAMaterialPrivate::GetBlendModeString(
                            Material->GetBlendMode()
                        );

                    const TAMaterialPrivate::FTAMaterialFeatureFlags
                        Flags =
                            TAMaterialPrivate::GetMaterialFeatureFlags(
                                Material
                            );

                    MaterialInfo.bMasked =
                        Flags.Masked;

                    MaterialInfo.bTwoSided =
                        Flags.TwoSided;

                    MaterialInfo.bUsesWorldPositionOffset =
                        Flags.UsesWorldPositionOffset;
                }


                ComponentInfo.Materials.Add(
                    MaterialInfo
                );
            }


            ActorInfo.StaticMeshComponents.Add(
                MoveTemp(ComponentInfo)
            );
        }

        if (bHasActorRenderBounds)
        {
            const FVector ActorBoundsSizeUU =
                ActorRenderBounds.GetSize();

            ActorInfo.BoundsOriginUU =
                ActorRenderBounds.GetCenter();

            ActorInfo.BoundsSizeUU =
                ActorBoundsSizeUU;

            ActorInfo.BoundsSizeMeters =
                UUToMeters(ActorBoundsSizeUU);

            ActorInfo.BoundsSizeKilometers =
                UUToKilometers(ActorBoundsSizeUU);
        }

        Result.Actors.Add(
            MoveTemp(ActorInfo)
        );
    }


    Result.bSuccess = true;

    Result.Message =
        FString::Printf(
            TEXT(
                "Collected render information for %d of %d selected Actor(s)."
            ),
            Result.Actors.Num(),
            Result.SelectedActorCount
        );

    return Result;
}

namespace TAMaterialRenderInfoPrivate
{
    static constexpr int32 MaxActors = 8;
    static constexpr int32 MaxMeshComponentsPerActor = 32;
    static constexpr int32 MaxMaterialsPerComponent = 32;
    static constexpr int32 MaxTexturesPerMaterial = 32;


    // Local mirror of the Engine-internal GetMaterialQualityLevelName()
    // (MaterialShared.cpp:256) — that symbol has no ENGINE_API and cannot
    // be linked from a plugin. Mapping must stay in sync with
    // EMaterialQualityLevel enum order: Low=0, High=1, Medium=2, Epic=3.
    static FString GetMaterialQualityLevelName(
        EMaterialQualityLevel::Type InQualityLevel)
    {
        static const FName Names[] =
        {
            FName(TEXT("Low")),
            FName(TEXT("High")),
            FName(TEXT("Medium")),
            FName(TEXT("Epic")),
        };

        const int32 Index = static_cast<int32>(InQualityLevel);

        return (Index >= 0 && Index < UE_ARRAY_COUNT(Names))
            ? Names[Index].ToString()
            : FString();
    }


    static void AddWarning(
        TArray<FString>& Warnings,
        const FString& Code,
        const FString& Detail)
    {
        if (Detail.IsEmpty())
        {
            Warnings.Add(Code);
        }
        else
        {
            Warnings.Add(
                FString::Printf(
                    TEXT("%s: %s"),
                    *Code,
                    *Detail
                )
            );
        }
    }


    static FString TextureGroupToString(TextureGroup Group)
    {
        if (const UEnum* Enum = StaticEnum<TextureGroup>())
        {
            return Enum->GetAuthoredNameStringByValue(
                static_cast<int64>(Group)
            );
        }

        return FString::Printf(
            TEXT("Unknown(%d)"),
            static_cast<int32>(Group)
        );
    }


    // Reports the textures actually used by the effective material
    // (UMaterialInstance overrides walk the parent chain). Deduplicated
    // by texture object and by path. Capped at MaxTexturesPerMaterial.
    static void CollectUsedTextures(
        UMaterialInterface* Material,
        TArray<FTAMaterialTextureDetail>& OutTextures,
        TArray<FString>& Warnings,
        bool& bTexturesTruncated)
    {
        bTexturesTruncated = false;

        TArray<UTexture*> UsedTextures;

        Material->GetUsedTextures(
            UsedTextures
        );


        TSet<const UTexture*> SeenObjects;
        TSet<FString> SeenPaths;


        for (UTexture* Texture : UsedTextures)
        {
            if (!IsValid(Texture))
            {
                AddWarning(
                    Warnings,
                    TEXT("TEXTURE_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "material %s returned an invalid texture object"
                        ),
                        *Material->GetName()
                    )
                );

                continue;
            }

            if (SeenObjects.Contains(Texture))
            {
                continue;
            }

            SeenObjects.Add(Texture);


            const FString TexturePath =
                Texture->GetPathName();

            if (SeenPaths.Contains(TexturePath))
            {
                continue;
            }

            SeenPaths.Add(TexturePath);


            FTAMaterialTextureDetail Info;

            Info.TextureName = Texture->GetName();
            Info.TexturePath = TexturePath;

            Info.TextureClass =
                Texture->GetClass()
                    ? Texture->GetClass()->GetPathName()
                    : TEXT("");

            Info.LODGroup =
                TextureGroupToString(
                    Texture->LODGroup.GetValue()
                );

            Info.NeverStream =
                Texture->NeverStream != 0;


            if (const UTexture2D* Texture2D =
                    Cast<UTexture2D>(Texture))
            {
                // Asset-level (source/import) dimensions and mip count.
                // Not resident VRAM, not the current streamed mip.
                Info.Width.bHasValue = true;
                Info.Width.Value = Texture2D->GetSizeX();

                Info.Height.bHasValue = true;
                Info.Height.Value = Texture2D->GetSizeY();

                Info.NumMips.bHasValue = true;
                Info.NumMips.Value = Texture2D->GetNumMips();

                Info.VirtualTextureStreaming.bHasValue = true;
                Info.VirtualTextureStreaming.Value =
                    Texture2D->VirtualTextureStreaming != 0;
            }
            else
            {
                // Dimensions stay null: not a UTexture2D.
                AddWarning(
                    Warnings,
                    TEXT("UNSUPPORTED_TEXTURE_TYPE"),
                    FString::Printf(
                        TEXT(
                            "%s (%s) is not a UTexture2D; dimensions are null"
                        ),
                        *TexturePath,
                        *Info.TextureClass
                    )
                );
            }


            if (OutTextures.Num() >= MaxTexturesPerMaterial)
            {
                bTexturesTruncated = true;
                break;
            }

            OutTextures.Add(
                MoveTemp(Info)
            );
        }
    }
}

FTAMaterialRenderResult
UTASceneRenderToolset::GetMaterialRenderInfo()
{
    using namespace TAMaterialRenderInfoPrivate;

    FTAMaterialRenderResult Result;


    // --------------------------------------------------
    // Editor
    // --------------------------------------------------

    if (!GEditor)
    {
        Result.Message = TEXT("GEditor is unavailable.");
        return Result;
    }


    UEditorActorSubsystem* ActorSubsystem =
        GEditor->GetEditorSubsystem<UEditorActorSubsystem>();

    if (!ActorSubsystem)
    {
        Result.Message =
            TEXT("UEditorActorSubsystem is unavailable.");

        return Result;
    }


    // --------------------------------------------------
    // Context
    // --------------------------------------------------

    Result.SchemaVersion = 1;

    {
        FString FeatureLevelName;

        GetFeatureLevelName(
            GMaxRHIFeatureLevel,
            FeatureLevelName
        );

        Result.Context.FeatureLevel =
            FeatureLevelName;
    }

    Result.Context.ShaderPlatform =
        GEditor
            ->GetActiveShaderPlatformFriendlyName()
            .ToString();

    {
        // Uses the local mirror in TAMaterialRenderInfoPrivate; the
        // Engine's GetMaterialQualityLevelName is not exported.
        Result.Context.MaterialQualityLevel =
            GetMaterialQualityLevelName(
                GetCachedScalabilityCVars().MaterialQualityLevel
            );
    }


    // --------------------------------------------------
    // Semantics
    // --------------------------------------------------

    Result.Semantics.Masked =
        TEXT(
            "masked is derived from the effective BlendMode "
            "(true when it is BLEND_Masked). "
            "This alone does not prove that the material causes "
            "alpha-testing or overdraw cost in the current frame."
        );

    Result.Semantics.TwoSided =
        TEXT(
            "twoSided reports the material's actual two-sided "
            "configuration. "
            "This alone does not prove that the material is shaded "
            "twice or that it causes extra GPU work in the current frame."
        );

    Result.Semantics.UsesWorldPositionOffset =
        TEXT(
            "usesWorldPositionOffset reports whether the material or a "
            "parent is configured with World Position Offset. "
            "This alone does not prove that the current frame is affected "
            "(e.g. shadow map page invalidation)."
        );

    Result.Semantics.TextureDimensions =
        TEXT(
            "width, height and numMips are asset-level dimensions and "
            "mip counts; they are not resident VRAM size, current "
            "streamed mip level or GPU memory usage. "
            "This alone does not prove texture memory cost."
        );


    // --------------------------------------------------
    // Selected Actors
    // --------------------------------------------------

    const TArray<AActor*> SelectedActors =
        ActorSubsystem->GetSelectedLevelActors();

    Result.SelectedActorCount =
        SelectedActors.Num();


    if (SelectedActors.IsEmpty())
    {
        Result.bSuccess = true;
        Result.Message =
            TEXT("No level Actors are currently selected.");

        return Result;
    }


    const int32 ActorCountToProcess =
        FMath::Min(
            SelectedActors.Num(),
            MaxActors
        );

    Result.ActorsTruncated =
        SelectedActors.Num() > MaxActors;


    // Summary accumulation (unique by path).
    TSet<FString> UniqueMaterialPaths;
    TSet<FString> UniqueTexturePaths;
    TSet<FString> MaskedMaterialPaths;
    TSet<FString> TranslucentMaterialPaths;
    TSet<FString> TwoSidedMaterialPaths;
    TSet<FString> WpoMaterialPaths;


    // --------------------------------------------------
    // Actors
    // --------------------------------------------------

    for (int32 ActorIndex = 0;
         ActorIndex < ActorCountToProcess;
         ++ActorIndex)
    {
        AActor* Actor = SelectedActors[ActorIndex];

        if (!IsValid(Actor))
        {
            continue;
        }


        FTAActorMaterialDetail ActorInfo;

        ActorInfo.ActorLabel = Actor->GetActorLabel();
        ActorInfo.ActorName = Actor->GetName();

        ActorInfo.ActorClass =
            Actor->GetClass()
                ? Actor->GetClass()->GetPathName()
                : TEXT("");


        TInlineComponentArray<UStaticMeshComponent*> MeshComponents;

        Actor->GetComponents(
            MeshComponents,
            false
        );


        const int32 ComponentCountToProcess =
            FMath::Min(
                MeshComponents.Num(),
                MaxMeshComponentsPerActor
            );

        ActorInfo.ComponentsTruncated =
            MeshComponents.Num() >
            MaxMeshComponentsPerActor;


        for (int32 ComponentIndex = 0;
             ComponentIndex < ComponentCountToProcess;
             ++ComponentIndex)
        {
            UStaticMeshComponent* MeshComponent =
                MeshComponents[ComponentIndex];

            if (!IsValid(MeshComponent))
            {
                AddWarning(
                    Result.Warnings,
                    TEXT("MESH_COMPONENT_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "actor %s: invalid UStaticMeshComponent"
                        ),
                        *Actor->GetActorLabel()
                    )
                );

                continue;
            }


            FTAMeshComponentMaterialDetail ComponentInfo;

            ComponentInfo.ComponentName =
                MeshComponent->GetName();

            ComponentInfo.ComponentClass =
                MeshComponent->GetClass()
                    ? MeshComponent->GetClass()->GetPathName()
                    : TEXT("");

            if (const UStaticMesh* StaticMesh =
                    MeshComponent->GetStaticMesh())
            {
                ComponentInfo.MeshName =
                    StaticMesh->GetName();
            }


            // Effective slots on the component
            // (component overrides included).
            ComponentInfo.MaterialSlotCount =
                MeshComponent->GetNumMaterials();

            const TArray<FName> SlotNames =
                MeshComponent->GetMaterialSlotNames();


            const int32 MaterialsToProcess =
                FMath::Min(
                    ComponentInfo.MaterialSlotCount,
                    MaxMaterialsPerComponent
                );

            ComponentInfo.MaterialsTruncated =
                ComponentInfo.MaterialSlotCount >
                MaxMaterialsPerComponent;


            for (int32 MaterialIndex = 0;
                 MaterialIndex < MaterialsToProcess;
                 ++MaterialIndex)
            {
                FTAMaterialDetail MaterialInfo;

                MaterialInfo.SlotIndex =
                    MaterialIndex;

                if (SlotNames.IsValidIndex(MaterialIndex) &&
                    SlotNames[MaterialIndex] != NAME_None)
                {
                    MaterialInfo.SlotName =
                        SlotNames[MaterialIndex].ToString();
                }


                // Component-level override material.
                UMaterialInterface* Material =
                    MeshComponent->GetMaterial(
                        MaterialIndex
                    );

                if (!IsValid(Material))
                {
                    AddWarning(
                        Result.Warnings,
                        TEXT("MATERIAL_NULL"),
                        FString::Printf(
                            TEXT(
                                "actor %s: component %s: slot %d"
                            ),
                            *Actor->GetActorLabel(),
                            *MeshComponent->GetName(),
                            MaterialIndex
                        )
                    );

                    ComponentInfo.Materials.Add(
                        MoveTemp(MaterialInfo)
                    );

                    continue;
                }


                MaterialInfo.MaterialName =
                    Material->GetName();

                MaterialInfo.MaterialPath =
                    Material->GetPathName();

                MaterialInfo.MaterialClass =
                    Material->GetClass()
                        ? Material->GetClass()->GetPathName()
                        : TEXT("");


                const EBlendMode BlendMode =
                    Material->GetBlendMode();

                MaterialInfo.BlendMode =
                    TAMaterialPrivate::GetBlendModeString(
                        BlendMode
                    );

                // Engine's official helper;
                // not "blendMode != Opaque".
                MaterialInfo.Translucent =
                    IsTranslucentBlendMode(
                        BlendMode
                    );

                const TAMaterialPrivate::FTAMaterialFeatureFlags
                    Flags =
                        TAMaterialPrivate::GetMaterialFeatureFlags(
                            Material
                        );

                MaterialInfo.Masked = Flags.Masked;
                MaterialInfo.TwoSided = Flags.TwoSided;
                MaterialInfo.UsesWorldPositionOffset =
                    Flags.UsesWorldPositionOffset;


                if (UMaterial* BaseMaterial =
                        Material->GetBaseMaterial())
                {
                    MaterialInfo.BaseMaterialName =
                        BaseMaterial->GetName();

                    MaterialInfo.BaseMaterialPath =
                        BaseMaterial->GetPathName();

                    MaterialInfo.MaterialDomain =
                        MaterialDomainString(
                            BaseMaterial->MaterialDomain
                        );
                }


                {
                    bool bDepthLimitReached = false;

                    TAMaterialPrivate::BuildMaterialParentChain(
                        Material,
                        MaterialInfo.ParentChain,
                        bDepthLimitReached
                    );

                    if (bDepthLimitReached)
                    {
                        AddWarning(
                            Result.Warnings,
                            TEXT("MATERIAL_PARENT_DEPTH_LIMIT"),
                            FString::Printf(
                                TEXT(
                                    "material %s: parent chain "
                                    "truncated at depth %d"
                                ),
                                *Material->GetPathName(),
                                TAMaterialPrivate::MaxParentChainDepth
                            )
                        );
                    }
                }


                if (MaterialInfo.Masked)
                {
                    MaterialInfo.OpacityMaskClipValue.bHasValue =
                        true;

                    MaterialInfo.OpacityMaskClipValue.Value =
                        Material->GetOpacityMaskClipValue();
                }
                // Non-masked: stays null — not applicable.
                // The value is never guessed.


                {
                    bool bTexturesTruncated = false;

                    CollectUsedTextures(
                        Material,
                        MaterialInfo.UsedTextures,
                        Result.Warnings,
                        bTexturesTruncated
                    );

                    MaterialInfo.UsedTextureCount =
                        MaterialInfo.UsedTextures.Num();

                    MaterialInfo.TexturesTruncated =
                        bTexturesTruncated;
                }


                // Summary accumulation.
                UniqueMaterialPaths.Add(
                    MaterialInfo.MaterialPath
                );

                if (MaterialInfo.Masked)
                {
                    MaskedMaterialPaths.Add(
                        MaterialInfo.MaterialPath
                    );
                }

                if (MaterialInfo.Translucent)
                {
                    TranslucentMaterialPaths.Add(
                        MaterialInfo.MaterialPath
                    );
                }

                if (MaterialInfo.TwoSided)
                {
                    TwoSidedMaterialPaths.Add(
                        MaterialInfo.MaterialPath
                    );
                }

                if (MaterialInfo.UsesWorldPositionOffset)
                {
                    WpoMaterialPaths.Add(
                        MaterialInfo.MaterialPath
                    );
                }

                for (const FTAMaterialTextureDetail& Texture :
                     MaterialInfo.UsedTextures)
                {
                    UniqueTexturePaths.Add(
                        Texture.TexturePath
                    );
                }


                ComponentInfo.Materials.Add(
                    MoveTemp(MaterialInfo)
                );
            }


            ActorInfo.MeshComponents.Add(
                MoveTemp(ComponentInfo)
            );
        }


        Result.Actors.Add(
            MoveTemp(ActorInfo)
        );
    }


    // --------------------------------------------------
    // Summary
    // --------------------------------------------------

    Result.Summary.UniqueMaterialCount =
        UniqueMaterialPaths.Num();

    Result.Summary.UniqueTextureCount =
        UniqueTexturePaths.Num();

    Result.Summary.MaskedMaterialCount =
        MaskedMaterialPaths.Num();

    Result.Summary.TranslucentMaterialCount =
        TranslucentMaterialPaths.Num();

    Result.Summary.TwoSidedMaterialCount =
        TwoSidedMaterialPaths.Num();

    Result.Summary.WpoMaterialCount =
        WpoMaterialPaths.Num();


    // --------------------------------------------------
    // Success
    // --------------------------------------------------

    Result.bSuccess = true;

    Result.Message =
        FString::Printf(
            TEXT(
                "Material render info collected for %d of %d "
                "selected Actor(s)."
            ),
            Result.Actors.Num(),
            Result.SelectedActorCount
        );

    return Result;
}


// ==================================================================
// GetShadowRenderSummary()
//
// Deterministic scene-wide shadow facts: shadow-casting lights and
// shadow caster components with their configuration. Facts only —
// no performance verdicts, no VSM invalidation claims.
// ==================================================================

namespace TAShadowRenderPrivate
{
    // Per-bucket entry cap (default Top 20; hard limit per spec = 32).
    static constexpr int32 MaxCandidateBucketEntries = 20;

    // Hard limit for caster-detail representation (spec "最多 32").
    static constexpr int32 MaxCasterDetailsHardLimit = 32;


    static FTANullableBoolean MakeNullableBoolean(bool bValue)
    {
        FTANullableBoolean Result;
        Result.bHasValue = true;
        Result.Value = bValue;
        return Result;
    }


    static FTANullableInt32 MakeNullableInt32(int32 Value)
    {
        FTANullableInt32 Result;
        Result.bHasValue = true;
        Result.Value = Value;
        return Result;
    }


    static FTANullableFloat32 MakeNullableFloat32(float Value)
    {
        FTANullableFloat32 Result;
        Result.bHasValue = true;
        Result.Value = Value;
        return Result;
    }


    static void AddWarning(
        TArray<FString>& Warnings,
        const TCHAR* Code,
        const FString& Detail)
    {
        Warnings.Add(
            FString::Printf(
                TEXT("%s: %s"),
                Code,
                *Detail
            )
        );
    }


    static FString LightTypeToString(
        const ULightComponentBase* Light)
    {
        // Spot derives from Point, so Spot must be checked first.
        if (Cast<URectLightComponent>(Light))
        {
            return TEXT("Rect");
        }

        if (Cast<USpotLightComponent>(Light))
        {
            return TEXT("Spot");
        }

        if (Cast<UPointLightComponent>(Light))
        {
            return TEXT("Point");
        }

        if (Cast<UDirectionalLightComponent>(Light))
        {
            return TEXT("Directional");
        }

        return TEXT("Other");
    }


    // --------------------------------------------------
    // Candidate sorting (deterministic, no composite score)
    // --------------------------------------------------

    // Instance sort key: procedural first (when > 0), then render
    // (when > 0), then logical. Display ordering only.
    static int64 GetInstanceSortKey(
        const FTAShadowCasterDetail& Caster)
    {
        if (Caster.ProceduralInstanceCount.bHasValue &&
            Caster.ProceduralInstanceCount.Value > 0)
        {
            return Caster.ProceduralInstanceCount.Value;
        }

        if (Caster.RenderInstanceCount.bHasValue &&
            Caster.RenderInstanceCount.Value > 0)
        {
            return Caster.RenderInstanceCount.Value;
        }

        if (Caster.LogicalInstanceCount.bHasValue)
        {
            return Caster.LogicalInstanceCount.Value;
        }

        return 0;
    }


    // Geometric bounds diagonal in meters (pure spatial fact).
    static float GetBoundsDiagonalMeters(
        const FTAShadowCasterDetail& Caster)
    {
        return Caster.BoundsSizeMeters.Size();
    }


    // Fully deterministic tiebreak for equal sort keys.
    static bool NameLess(
        const FTAShadowCasterDetail& A,
        const FTAShadowCasterDetail& B)
    {
        if (A.ComponentName != B.ComponentName)
        {
            return A.ComponentName < B.ComponentName;
        }

        if (A.ActorLabel != B.ActorLabel)
        {
            return A.ActorLabel < B.ActorLabel;
        }

        return A.ActorClass < B.ActorClass;
    }


    static void SortAndCapBucket(
        TArray<FTAShadowCasterDetail>& Bucket,
        bool bSortByBounds,
        bool& bOutTruncated)
    {
        Bucket.Sort(
            [bSortByBounds](
                const FTAShadowCasterDetail& A,
                const FTAShadowCasterDetail& B)
            {
                if (bSortByBounds)
                {
                    const float DiagonalA =
                        GetBoundsDiagonalMeters(A);

                    const float DiagonalB =
                        GetBoundsDiagonalMeters(B);

                    if (DiagonalA != DiagonalB)
                    {
                        return DiagonalA > DiagonalB;
                    }
                }
                else
                {
                    const int64 KeyA =
                        GetInstanceSortKey(A);

                    const int64 KeyB =
                        GetInstanceSortKey(B);

                    if (KeyA != KeyB)
                    {
                        return KeyA > KeyB;
                    }
                }

                return NameLess(A, B);
            }
        );

        if (Bucket.Num() > MaxCandidateBucketEntries)
        {
            Bucket.SetNum(MaxCandidateBucketEntries);
            bOutTruncated = true;
        }
    }


    // --------------------------------------------------
    // Caster detail builders
    // --------------------------------------------------

    // Material feature flags only — deliberately no texture
    // enumeration (scene-wide GetUsedTextures would explode the JSON
    // size and emit texture warnings for every caster).
    static void AggregateMaterialFeatures(
        const UMeshComponent* Component,
        FTAShadowCasterDetail& Detail,
        TArray<FString>& Warnings)
    {
        Detail.MaterialSlotCount =
            Component->GetNumMaterials();

        for (int32 SlotIndex = 0;
             SlotIndex < Detail.MaterialSlotCount;
             ++SlotIndex)
        {
            const UMaterialInterface* Material =
                Component->GetMaterial(SlotIndex);

            if (!IsValid(Material))
            {
                // Defensive: indices below GetNumMaterials()
                // should always resolve.
                AddWarning(
                    Warnings,
                    TEXT("MATERIAL_FEATURE_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: material slot %d of %d resolved to null"
                        ),
                        *Component->GetName(),
                        SlotIndex,
                        Detail.MaterialSlotCount
                    )
                );

                continue;
            }

            const TAMaterialPrivate::FTAMaterialFeatureFlags
                Flags =
                    TAMaterialPrivate::GetMaterialFeatureFlags(
                        Material
                    );

            if (Flags.Masked)
            {
                ++Detail.MaterialFeatures.MaskedMaterialCount;
                Detail.MaterialFeatures.AnyMasked = true;
            }

            if (Flags.TwoSided)
            {
                ++Detail.MaterialFeatures.TwoSidedMaterialCount;
                Detail.MaterialFeatures.AnyTwoSided = true;
            }

            if (Flags.UsesWorldPositionOffset)
            {
                ++Detail.MaterialFeatures.WpoMaterialCount;
                Detail.MaterialFeatures.AnyWPO = true;
            }
        }
    }


    static FTAShadowCasterDetail BuildStaticMeshFamilyCasterDetail(
        const AActor* Actor,
        const UStaticMeshComponent* Component,
        TArray<FString>& Warnings)
    {
        FTAShadowCasterDetail Detail;

        Detail.ActorLabel = Actor->GetActorLabel();
        Detail.ActorClass = Actor->GetClass()
            ? Actor->GetClass()->GetPathName()
            : TEXT("");

        Detail.ComponentName = Component->GetName();
        Detail.ComponentClass = Component->GetClass()
            ? Component->GetClass()->GetPathName()
            : TEXT("");

        // Same detection order as GetSelectedActorRenderInfo().
        if (TASelectedActorPrivate::IsPCGProceduralISMComponent(
                Component))
        {
            Detail.ComponentType = TEXT("PCGProceduralISM");
        }
        else if (
            Cast<UHierarchicalInstancedStaticMeshComponent>(
                Component))
        {
            Detail.ComponentType = TEXT("HISM");
        }
        else if (
            Cast<UInstancedStaticMeshComponent>(
                Component))
        {
            Detail.ComponentType = TEXT("ISM");
        }
        else
        {
            Detail.ComponentType = TEXT("StaticMesh");
        }

        Detail.Mobility =
            TASelectedActorPrivate::MobilityToString(
                Component->GetMobility()
            );

        // Gate guarantees CastShadow == true here.
        Detail.CastShadow = Component->CastShadow;

        Detail.CastStaticShadow =
            MakeNullableBoolean(
                Component->bCastStaticShadow
            );

        Detail.CastDynamicShadow =
            MakeNullableBoolean(
                Component->bCastDynamicShadow
            );


        // -----------------------------
        // Instance counts
        // -----------------------------

        if (Detail.ComponentType == TEXT("PCGProceduralISM"))
        {
            if (Component->FindFunction(
                    TEXT("GetNumInstances")) == nullptr)
            {
                AddWarning(
                    Warnings,
                    TEXT("CASTER_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: PCG GetNumInstances function not found; "
                            "proceduralInstanceCount stays null"
                        ),
                        *Component->GetName()
                    )
                );
            }
            else
            {
                Detail.ProceduralInstanceCount =
                    MakeNullableInt32(
                        TASelectedActorPrivate::
                            GetPCGProceduralInstanceCount(
                                const_cast<UStaticMeshComponent*>(
                                    Component
                                )
                            )
                    );
            }
        }
        else if (
            const UInstancedStaticMeshComponent* ISM =
                Cast<UInstancedStaticMeshComponent>(
                    Component))
        {
            Detail.LogicalInstanceCount =
                MakeNullableInt32(
                    ISM->GetInstanceCount()
                );

            Detail.RenderInstanceCount =
                MakeNullableInt32(
                    ISM->GetNumRenderInstances()
                );
        }

        // StaticMesh type: all instance fields stay null.


        // -----------------------------
        // Bounds
        // -----------------------------

        Detail.BoundsSizeMeters =
            TASelectedActorPrivate::UUToMeters(
                Component->GetBounds().BoxExtent * 2.0
            );


        // -----------------------------
        // Nanite (asset configuration only)
        // -----------------------------

        if (const UStaticMesh* StaticMesh =
                Component->GetStaticMesh();
            IsValid(StaticMesh))
        {
            Detail.MeshName = StaticMesh->GetName();

            Detail.NaniteConfigured =
                MakeNullableBoolean(
                    StaticMesh->IsNaniteEnabled()
                );

            Detail.HasValidNaniteData =
                StaticMesh->HasValidNaniteData();
        }

        Detail.ForceDisableNanite =
            Component->bForceDisableNanite;

        Detail.DisallowNanite =
            Component->bDisallowNanite;


        // -----------------------------
        // Materials (feature flags only)
        // -----------------------------

        AggregateMaterialFeatures(
            Component,
            Detail,
            Warnings
        );

        return Detail;
    }


    static FTAShadowCasterDetail BuildSkeletalMeshCasterDetail(
        const AActor* Actor,
        const USkeletalMeshComponent* Component,
        TArray<FString>& Warnings)
    {
        FTAShadowCasterDetail Detail;

        Detail.ActorLabel = Actor->GetActorLabel();
        Detail.ActorClass = Actor->GetClass()
            ? Actor->GetClass()->GetPathName()
            : TEXT("");

        Detail.ComponentName = Component->GetName();
        Detail.ComponentClass = Component->GetClass()
            ? Component->GetClass()->GetPathName()
            : TEXT("");

        Detail.ComponentType = TEXT("SkeletalMesh");

        Detail.Mobility =
            TASelectedActorPrivate::MobilityToString(
                Component->GetMobility()
            );

        Detail.CastShadow = Component->CastShadow;

        Detail.CastStaticShadow =
            MakeNullableBoolean(
                Component->bCastStaticShadow
            );

        Detail.CastDynamicShadow =
            MakeNullableBoolean(
                Component->bCastDynamicShadow
            );

        // Skeletal meshes: no instancing, no Nanite.
        // Instance and Nanite fields stay null on purpose.

        Detail.BoundsSizeMeters =
            TASelectedActorPrivate::UUToMeters(
                Component->GetBounds().BoxExtent * 2.0
            );

        if (USkeletalMesh* SkeletalMesh =
                Component->GetSkeletalMeshAsset();
            IsValid(SkeletalMesh))
        {
            Detail.MeshName = SkeletalMesh->GetName();
        }

        AggregateMaterialFeatures(
            Component,
            Detail,
            Warnings
        );

        return Detail;
    }
}


FTAShadowRenderResult
UTASceneRenderToolset::GetShadowRenderSummary()
{
    using namespace TAShadowRenderPrivate;

    FTAShadowRenderResult Result;


    // --------------------------------------------------
    // Editor / World
    // --------------------------------------------------

    if (!GEditor)
    {
        Result.Message = TEXT("GEditor is unavailable.");
        return Result;
    }

    UWorld* World = GEditor->GetEditorWorldContext(false).World();

    if (!World)
    {
        Result.Message = TEXT("Editor World is unavailable.");
        return Result;
    }


    // --------------------------------------------------
    // Context
    // --------------------------------------------------

    Result.SchemaVersion = 1;

    if (World->GetPackage())
    {
        Result.Context.LevelPackage =
            World->GetPackage()->GetName();
    }

    Result.Context.WorldName = World->GetName();

    Result.Context.VirtualShadowMapsEnabled =
        TASceneRenderSummaryPrivate::GetCVarInt(
            TEXT("r.Shadow.Virtual.Enable")
        ) > 0;

    {
        FString FeatureLevelName;

        GetFeatureLevelName(
            GMaxRHIFeatureLevel,
            FeatureLevelName
        );

        Result.Context.FeatureLevel =
            FeatureLevelName;
    }

    Result.Context.ShaderPlatform =
        GEditor
            ->GetActiveShaderPlatformFriendlyName()
            .ToString();


    // --------------------------------------------------
    // Semantics (verbatim per spec)
    // --------------------------------------------------

    Result.Semantics.WpoCaster =
        TEXT(
            "Caster uses at least one material configured with WPO. "
            "This alone does not prove Virtual Shadow Map invalidation."
        );

    Result.Semantics.MaskedCaster =
        TEXT(
            "Caster uses at least one Masked material. "
            "This alone does not prove high shadow GPU cost."
        );

    Result.Semantics.TwoSidedCaster =
        TEXT(
            "Caster uses at least one Two-Sided material. "
            "This alone does not prove doubled shadow cost."
        );

    Result.Semantics.NonNaniteCaster =
        TEXT(
            "Nanite is not configured for this caster mesh. "
            "This is a configuration fact and does not mean "
            "Nanite is unsupported."
        );

    Result.Semantics.Bounds =
        TEXT(
            "Bounds size is a spatial fact. "
            "Large bounds do not by themselves prove poor culling "
            "or high GPU cost."
        );

    Result.Semantics.InstanceCount =
        TEXT(
            "Instance counts are scene structure facts, "
            "not current-frame visible shadow instance counts."
        );


    // --------------------------------------------------
    // Scene traversal (single pass)
    // --------------------------------------------------

    TArray<FTAShadowCasterDetail> AllCasters;
    TMap<FString, int32> UnsupportedCasterTypeCounts;

    for (TActorIterator<AActor> It(World); It; ++It)
    {
        AActor* Actor = *It;

        if (!IsValid(Actor) || Actor->IsTemplate())
        {
            continue;
        }

        TInlineComponentArray<UActorComponent*> Components;
        Actor->GetComponents(Components);

        for (UActorComponent* Component : Components)
        {
            if (!IsValid(Component))
            {
                continue;
            }


            // ------------------------------------------
            // Lights
            // ------------------------------------------

            if (ULightComponentBase* Light =
                    Cast<ULightComponentBase>(Component))
            {
                ++Result.Summary.TotalLightCount;

                // Same口径 as GetSceneRenderSummary:
                // CastShadows && bAffectsWorld.
                if (!(Light->CastShadows && Light->bAffectsWorld))
                {
                    continue;
                }

                ++Result.Summary.ShadowCastingLightCount;

                FTAShadowedLightInfo LightInfo;

                LightInfo.ActorLabel =
                    Actor->GetActorLabel();

                LightInfo.ActorName =
                    Actor->GetName();

                LightInfo.ComponentName =
                    Light->GetName();

                if (Light->GetClass())
                {
                    LightInfo.ComponentClass =
                        Light->GetClass()->GetPathName();
                }
                else
                {
                    AddWarning(
                        Result.Warnings,
                        TEXT("LIGHT_QUERY_FAILED"),
                        FString::Printf(
                            TEXT(
                                "%s: light component class is null"
                            ),
                            *Light->GetName()
                        )
                    );
                }

                LightInfo.LightType =
                    LightTypeToString(Light);

                LightInfo.Mobility =
                    TASelectedActorPrivate::MobilityToString(
                        Light->GetMobility()
                    );

                LightInfo.Visible = Light->IsVisible();

                LightInfo.AffectsWorld =
                    Light->bAffectsWorld;

                LightInfo.CastShadows =
                    Light->CastShadows;

                LightInfo.CastStaticShadows =
                    MakeNullableBoolean(
                        Light->CastStaticShadows
                    );

                LightInfo.CastDynamicShadows =
                    MakeNullableBoolean(
                        Light->CastDynamicShadows
                    );

                LightInfo.Intensity =
                    MakeNullableFloat32(
                        Light->Intensity
                    );

                // Attenuation radius exists on local lights only;
                // directional lights stay null (not applicable).
                if (const ULocalLightComponent* LocalLight =
                        Cast<ULocalLightComponent>(Light))
                {
                    LightInfo.AttenuationRadiusUU =
                        MakeNullableFloat32(
                            LocalLight->AttenuationRadius
                        );

                    LightInfo.AttenuationRadiusMeters =
                        MakeNullableFloat32(
                            TASelectedActorPrivate::UUToMeters(
                                LocalLight->AttenuationRadius
                            )
                        );
                }

                // ShadowResolutionScale lives on ULightComponent.
                if (const ULightComponent* FullLight =
                        Cast<ULightComponent>(Light))
                {
                    LightInfo.ShadowResolutionScale =
                        MakeNullableFloat32(
                            FullLight->ShadowResolutionScale
                        );
                }

                Result.ShadowedLights.Add(
                    MoveTemp(LightInfo)
                );

                continue;
            }


            // ------------------------------------------
            // Shadow casters (StaticMesh family)
            //
            // Caster gate: registered + visible + CastShadow.
            // A component with CastShadow == false is NEVER added
            // because of its material flags.
            // ------------------------------------------

            if (UStaticMeshComponent* StaticMeshComponent =
                    Cast<UStaticMeshComponent>(Component))
            {
                if (StaticMeshComponent->IsRegistered() &&
                    StaticMeshComponent->IsVisible() &&
                    StaticMeshComponent->CastShadow)
                {
                    AllCasters.Add(
                        BuildStaticMeshFamilyCasterDetail(
                            Actor,
                            StaticMeshComponent,
                            Result.Warnings
                        )
                    );
                }

                continue;
            }


            // ------------------------------------------
            // Shadow casters (skeletal, low-cost addition)
            // ------------------------------------------

            if (USkeletalMeshComponent* SkeletalMeshComponent =
                    Cast<USkeletalMeshComponent>(Component))
            {
                if (SkeletalMeshComponent->IsRegistered() &&
                    SkeletalMeshComponent->IsVisible() &&
                    SkeletalMeshComponent->CastShadow)
                {
                    AllCasters.Add(
                        BuildSkeletalMeshCasterDetail(
                            Actor,
                            SkeletalMeshComponent,
                            Result.Warnings
                        )
                    );
                }

                continue;
            }


            // ------------------------------------------
            // Other shadow-casting primitives (V1 out of scope)
            // ------------------------------------------

            if (const UPrimitiveComponent* Primitive =
                    Cast<UPrimitiveComponent>(Component))
            {
                if (Primitive->IsRegistered() &&
                    Primitive->IsVisible() &&
                    Primitive->CastShadow)
                {
                    const FString ClassName =
                        Component->GetClass()
                            ? Component->GetClass()->GetName()
                            : TEXT("Unknown");

                    ++UnsupportedCasterTypeCounts.FindOrAdd(
                        ClassName
                    );
                }
            }
        }
    }


    // --------------------------------------------------
    // Summary (based on the FULL scan, never truncated)
    // --------------------------------------------------

    for (const FTAShadowCasterDetail& Caster : AllCasters)
    {
        ++Result.Summary.ShadowCasterComponentCount;

        if (Caster.ComponentType == TEXT("StaticMesh"))
        {
            ++Result.Summary.StaticMeshCasterCount;
        }
        else if (Caster.ComponentType == TEXT("ISM"))
        {
            ++Result.Summary.IsmCasterCount;
        }
        else if (Caster.ComponentType == TEXT("HISM"))
        {
            ++Result.Summary.HismCasterCount;
        }
        else if (Caster.ComponentType == TEXT("PCGProceduralISM"))
        {
            ++Result.Summary.PcgProceduralCasterCount;
        }
        // SkeletalMesh casters have no dedicated counter in V1.

        if (Caster.Mobility == TEXT("Static"))
        {
            ++Result.Summary.StaticMobilityCasterCount;
        }
        else if (Caster.Mobility == TEXT("Stationary"))
        {
            ++Result.Summary.StationaryMobilityCasterCount;
        }
        else if (Caster.Mobility == TEXT("Movable"))
        {
            ++Result.Summary.MovableMobilityCasterCount;
        }

        const bool bNaniteConfigured =
            Caster.NaniteConfigured.bHasValue &&
            Caster.NaniteConfigured.Value;

        if (bNaniteConfigured)
        {
            ++Result.Summary.NaniteConfiguredCasterCount;
        }
        else
        {
            // Includes "not applicable" (e.g. skeletal meshes).
            ++Result.Summary.NonNaniteConfiguredCasterCount;
        }

        if (Caster.MaterialFeatures.AnyMasked)
        {
            ++Result.Summary.MaskedCasterCount;
        }

        if (Caster.MaterialFeatures.AnyTwoSided)
        {
            ++Result.Summary.TwoSidedCasterCount;
        }

        if (Caster.MaterialFeatures.AnyWPO)
        {
            ++Result.Summary.WpoCasterCount;
        }

        if (Caster.MaterialFeatures.AnyMasked &&
            Caster.MaterialFeatures.AnyWPO)
        {
            ++Result.Summary.MaskedAndWpoCasterCount;
        }

        if (Caster.LogicalInstanceCount.bHasValue)
        {
            Result.Summary.TotalLogicalInstances +=
                Caster.LogicalInstanceCount.Value;
        }

        if (Caster.RenderInstanceCount.bHasValue)
        {
            Result.Summary.TotalRenderInstances +=
                Caster.RenderInstanceCount.Value;
        }

        if (Caster.ProceduralInstanceCount.bHasValue)
        {
            Result.Summary.TotalProceduralInstances +=
                Caster.ProceduralInstanceCount.Value;
        }
    }


    // --------------------------------------------------
    // Candidate buckets (deterministic, capped)
    // --------------------------------------------------

    Result.CasterCandidates.TopByInstanceCount = AllCasters;

    SortAndCapBucket(
        Result.CasterCandidates.TopByInstanceCount,
        false,
        Result.CandidateBucketsTruncated
    );

    Result.CasterCandidates.TopByBoundsSize = AllCasters;

    SortAndCapBucket(
        Result.CasterCandidates.TopByBoundsSize,
        true,
        Result.CandidateBucketsTruncated
    );

    for (const FTAShadowCasterDetail& Caster : AllCasters)
    {
        if (Caster.MaterialFeatures.AnyWPO)
        {
            Result.CasterCandidates.WpoCasters.Add(Caster);
        }

        if (Caster.MaterialFeatures.AnyMasked)
        {
            Result.CasterCandidates.MaskedCasters.Add(Caster);
        }

        if (Caster.MaterialFeatures.AnyTwoSided)
        {
            Result.CasterCandidates.TwoSidedCasters.Add(Caster);
        }

        if (Caster.Mobility == TEXT("Movable"))
        {
            Result.CasterCandidates.MovableCasters.Add(Caster);
        }

        // Includes "not applicable" (e.g. skeletal meshes):
        // they are also not Nanite-configured.
        if (!(Caster.NaniteConfigured.bHasValue &&
              Caster.NaniteConfigured.Value))
        {
            Result.CasterCandidates.NonNaniteCasters.Add(Caster);
        }
    }

    SortAndCapBucket(
        Result.CasterCandidates.WpoCasters,
        false,
        Result.CandidateBucketsTruncated
    );

    SortAndCapBucket(
        Result.CasterCandidates.MaskedCasters,
        false,
        Result.CandidateBucketsTruncated
    );

    SortAndCapBucket(
        Result.CasterCandidates.TwoSidedCasters,
        false,
        Result.CandidateBucketsTruncated
    );

    SortAndCapBucket(
        Result.CasterCandidates.MovableCasters,
        false,
        Result.CandidateBucketsTruncated
    );

    SortAndCapBucket(
        Result.CasterCandidates.NonNaniteCasters,
        false,
        Result.CandidateBucketsTruncated
    );


    // --------------------------------------------------
    // Truncation flags + warnings
    // --------------------------------------------------

    Result.CasterDetailsTruncated =
        AllCasters.Num() > MaxCasterDetailsHardLimit;

    {
        TArray<FString> UnsupportedTypeNames;

        UnsupportedCasterTypeCounts.GetKeys(
            UnsupportedTypeNames
        );

        UnsupportedTypeNames.Sort();

        for (const FString& TypeName : UnsupportedTypeNames)
        {
            AddWarning(
                Result.Warnings,
                TEXT("UNSUPPORTED_CASTER_TYPE"),
                FString::Printf(
                    TEXT(
                        "%s x %d shadow-casting component(s) of "
                        "unsupported type (not counted as casters)"
                    ),
                    *TypeName,
                    UnsupportedCasterTypeCounts[TypeName]
                )
            );
        }
    }


    // --------------------------------------------------
    // Success
    // --------------------------------------------------

    Result.bSuccess = true;

    Result.Message =
        FString::Printf(
            TEXT(
                "Shadow render summary collected: "
                "%d shadow-casting light(s), "
                "%d shadow caster component(s)."
            ),
            Result.Summary.ShadowCastingLightCount,
            Result.Summary.ShadowCasterComponentCount
        );

    return Result;
}


// ==============================================================
// GetFoliageRenderSummary()
// ==============================================================


namespace TASceneFoliagePrivate
{
    // Per-bucket entry cap (default Top 20; hard limit per spec = 32).
    static constexpr int32 MaxFoliageBucketEntries = 20;

    // Hard limit for component-detail representation (spec "最多 32").
    static constexpr int32 MaxFoliageDetailsHardLimit = 32;


    // Local nullable helpers. The shadow namespace is frozen (07);
    // foliage keeps its own copies to avoid touching it.
    static FTANullableBoolean MakeNullableBoolean(bool bValue)
    {
        FTANullableBoolean Result;
        Result.bHasValue = true;
        Result.Value = bValue;
        return Result;
    }


    static FTANullableInt32 MakeNullableInt32(int32 Value)
    {
        FTANullableInt32 Result;
        Result.bHasValue = true;
        Result.Value = Value;
        return Result;
    }


    static FTANullableFloat32 MakeNullableFloat32(float Value)
    {
        FTANullableFloat32 Result;
        Result.bHasValue = true;
        Result.Value = Value;
        return Result;
    }


    static void AddWarning(
        TArray<FString>& Warnings,
        const TCHAR* Code,
        const FString& Detail)
    {
        Warnings.Add(
            FString::Printf(
                TEXT("%s: %s"),
                Code,
                *Detail
            )
        );
    }


    // --------------------------------------------------
    // Class-based category detection
    //
    // UPCGProceduralISMComponent's header is PRIVATE, so all three
    // classes are resolved through FindObject + IsChildOf. No
    // name-string heuristics.
    // --------------------------------------------------

    static UClass* FindFoliageClass(const TCHAR* ObjectPath)
    {
        // A null outer searches any package; no load is triggered.
        return FindObject<UClass>(nullptr, ObjectPath);
    }


    // "LandscapeGrass" | "Foliage" | "PCGProceduralISM" | ""
    // (empty = not in the foliage categories).
    static FString GetSourceCategory(
        const UStaticMeshComponent* Component)
    {
        if (!Component || !Component->GetClass())
        {
            return TEXT("");
        }

        if (const UClass* GrassClass =
                FindFoliageClass(
                    TEXT(
                        "/Script/Foliage."
                        "GrassInstancedStaticMeshComponent"
                    )
                ))
        {
            if (Component->IsA(GrassClass))
            {
                return TEXT("LandscapeGrass");
            }
        }

        if (const UClass* FoliageClass =
                FindFoliageClass(
                    TEXT(
                        "/Script/Foliage."
                        "FoliageInstancedStaticMeshComponent"
                    )
                ))
        {
            if (Component->IsA(FoliageClass))
            {
                return TEXT("Foliage");
            }
        }

        if (const UClass* PcgClass =
                FindFoliageClass(
                    TEXT("/Script/PCG.PCGProceduralISMComponent")
                ))
        {
            if (Component->IsA(PcgClass))
            {
                return TEXT("PCGProceduralISM");
            }
        }

        return TEXT("");
    }


    // --------------------------------------------------
    // Culling facts
    // --------------------------------------------------

    static FTASceneFoliageCulling BuildCulling(
        const UStaticMeshComponent* Component,
        TArray<FString>& Warnings)
    {
        FTASceneFoliageCulling Culling;

        // Desired / cached max draw distances exist on every
        // primitive (UE units = cm, converted here).
        Culling.MaxDrawDistanceUU =
            Component->LDMaxDrawDistance;

        Culling.MaxDrawDistanceMeters =
            TASelectedActorPrivate::UUToMeters(
                Component->LDMaxDrawDistance
            );

        Culling.CachedMaxDrawDistanceUU =
            Component->CachedMaxDrawDistance;

        Culling.CachedMaxDrawDistanceMeters =
            TASelectedActorPrivate::UUToMeters(
                Component->CachedMaxDrawDistance
            );

        // Start/end cull distances: ISM family via the native
        // getter; PCGProceduralISM via its BlueprintCallable
        // GetCullDistances (private header, so FindFunction).
        int32 StartCull = 0;
        int32 EndCull = 0;
        bool bHasStartEnd = false;

        if (const UInstancedStaticMeshComponent* ISM =
                Cast<UInstancedStaticMeshComponent>(Component))
        {
            ISM->GetCullDistances(StartCull, EndCull);
            bHasStartEnd = true;
        }
        else if (TASelectedActorPrivate::
                     IsPCGProceduralISMComponent(Component))
        {
            UFunction* Function =
                Component->FindFunction(
                    TEXT("GetCullDistances")
                );

            if (!Function)
            {
                AddWarning(
                    Warnings,
                    TEXT("FOLIAGE_CULL_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: PCGProceduralISMComponent "
                            "GetCullDistances function not found"
                        ),
                        *Component->GetName()
                    )
                );
            }
            else
            {
                struct FGetCullDistancesParams
                {
                    int32 OutStartCullDistance = 0;
                    int32 OutEndCullDistance = 0;
                };

                FGetCullDistancesParams Params;

                const_cast<UStaticMeshComponent*>(Component)
                    ->ProcessEvent(Function, &Params);

                StartCull =
                    Params.OutStartCullDistance;

                EndCull =
                    Params.OutEndCullDistance;

                bHasStartEnd = true;
            }
        }

        if (bHasStartEnd)
        {
            Culling.StartCullDistanceUU =
                MakeNullableFloat32(
                    static_cast<float>(StartCull)
                );

            Culling.StartCullDistanceMeters =
                MakeNullableFloat32(
                    static_cast<float>(StartCull) * 0.01f
                );

            Culling.EndCullDistanceUU =
                MakeNullableFloat32(
                    static_cast<float>(EndCull)
                );

            Culling.EndCullDistanceMeters =
                MakeNullableFloat32(
                    static_cast<float>(EndCull) * 0.01f
                );

            // UE 5.8.1 semantics ("0 disables"):
            // end cull distance > 0 means finite distance
            // culling is configured.
            Culling.FiniteEndCullDistance =
                MakeNullableBoolean(EndCull > 0);
        }

        return Culling;
    }


    // --------------------------------------------------
    // LOD facts (asset configuration only)
    // --------------------------------------------------

    static FTASceneFoliageLOD BuildLOD(
        const UStaticMeshComponent* Component,
        UStaticMesh* StaticMesh,
        TArray<FString>& Warnings)
    {
        FTASceneFoliageLOD Lod;

        Lod.ForcedLOD =
            Component->ForcedLodModel;

        Lod.MinLOD =
            Component->MinLOD;

        // Lod.CurrentFrameLOD stays null on purpose: this tool
        // reads asset configuration, not current-frame LOD state.

        if (!IsValid(StaticMesh))
        {
            return Lod;
        }

        const int32 LODCount =
            StaticMesh->GetNumLODs();

        Lod.LodCount =
            MakeNullableInt32(LODCount);

        const FStaticMeshRenderData* RenderData =
            StaticMesh->GetRenderData();

        if (!RenderData)
        {
            AddWarning(
                Warnings,
                TEXT("FOLIAGE_LOD_QUERY_FAILED"),
                FString::Printf(
                    TEXT(
                        "%s: mesh %s has no render data"
                    ),
                    *Component->GetName(),
                    *StaticMesh->GetName()
                )
            );

            return Lod;
        }

        for (int32 LODIndex = 0;
             LODIndex < LODCount;
             ++LODIndex)
        {
            FTASceneFoliageLODInfo Info;

            Info.LodIndex = LODIndex;

            Info.TriangleCount =
                MakeNullableInt32(
                    StaticMesh->GetNumTriangles(LODIndex)
                );

            if (RenderData->LODResources.IsValidIndex(
                    LODIndex))
            {
                Info.VertexCount =
                    MakeNullableInt32(
                        RenderData
                            ->LODResources[LODIndex]
                            .GetNumVertices()
                    );
            }

            if (LODIndex <
                UE_ARRAY_COUNT(RenderData->ScreenSize))
            {
                // FPerPlatformFloat::Default (platform default).
                Info.ScreenSize =
                    MakeNullableFloat32(
                        RenderData
                            ->ScreenSize[LODIndex]
                            .Default
                    );
            }

            Lod.Lods.Add(MoveTemp(Info));
        }

        return Lod;
    }


    // --------------------------------------------------
    // Material facts (per slot; no texture queries)
    // --------------------------------------------------

    static void BuildMaterials(
        const UMeshComponent* Component,
        FTASceneFoliageComponent& Detail,
        TArray<FString>& Warnings)
    {
        Detail.MaterialSlotCount =
            Component->GetNumMaterials();

        for (int32 SlotIndex = 0;
             SlotIndex < Detail.MaterialSlotCount;
             ++SlotIndex)
        {
            const UMaterialInterface* Material =
                Component->GetMaterial(SlotIndex);

            if (!IsValid(Material))
            {
                // Defensive: indices below GetNumMaterials()
                // should always resolve.
                AddWarning(
                    Warnings,
                    TEXT("FOLIAGE_MATERIAL_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: material slot %d of %d "
                            "resolved to null"
                        ),
                        *Component->GetName(),
                        SlotIndex,
                        Detail.MaterialSlotCount
                    )
                );

                continue;
            }

            const TAMaterialPrivate::FTAMaterialFeatureFlags
                Flags =
                    TAMaterialPrivate::GetMaterialFeatureFlags(
                        Material
                    );

            FTASceneFoliageMaterialInfo Info;

            Info.SlotIndex = SlotIndex;

            Info.MaterialName =
                Material->GetName();

            Info.BlendMode =
                TAMaterialPrivate::GetBlendModeString(
                    Material->GetBlendMode()
                );

            Info.Masked = Flags.Masked;

            Info.TwoSided = Flags.TwoSided;

            Info.UsesWorldPositionOffset =
                Flags.UsesWorldPositionOffset;

            if (Flags.Masked)
            {
                ++Detail.MaterialFeatures
                    .MaskedMaterialCount;

                Detail.MaterialFeatures.AnyMasked = true;
            }

            if (Flags.TwoSided)
            {
                ++Detail.MaterialFeatures
                    .TwoSidedMaterialCount;

                Detail.MaterialFeatures.AnyTwoSided = true;
            }

            if (Flags.UsesWorldPositionOffset)
            {
                ++Detail.MaterialFeatures
                    .WpoMaterialCount;

                Detail.MaterialFeatures.AnyWPO = true;
            }

            Detail.Materials.Add(MoveTemp(Info));
        }
    }


    // --------------------------------------------------
    // Component detail builder
    // --------------------------------------------------

    static FTASceneFoliageComponent BuildComponentDetail(
        const AActor* Actor,
        const UStaticMeshComponent* Component,
        const FString& SourceCategory,
        TArray<FString>& Warnings)
    {
        FTASceneFoliageComponent Detail;

        Detail.ActorLabel = Actor->GetActorLabel();

        Detail.ActorClass = Actor->GetClass()
            ? Actor->GetClass()->GetPathName()
            : TEXT("");

        Detail.ComponentName = Component->GetName();

        Detail.ComponentClass = Component->GetClass()
            ? Component->GetClass()->GetPathName()
            : TEXT("");

        Detail.SourceCategory = SourceCategory;

        Detail.Mobility =
            TASelectedActorPrivate::MobilityToString(
                Component->Mobility
            );

        Detail.Visible = Component->IsVisible();

        Detail.Registered = Component->IsRegistered();

        Detail.CastShadow = Component->CastShadow;

        // Instance component type. PCGProceduralISM derives from
        // UStaticMeshComponent, not from the ISM family.
        if (Component->IsA(
                UHierarchicalInstancedStaticMeshComponent::
                    StaticClass()))
        {
            Detail.InstanceComponentType = TEXT("HISM");
        }
        else if (Component->IsA(
                     UInstancedStaticMeshComponent::
                         StaticClass()))
        {
            Detail.InstanceComponentType = TEXT("ISM");
        }
        else
        {
            Detail.InstanceComponentType = TEXT("Other");
        }

        // Mesh asset + Nanite configuration facts.
        UStaticMesh* StaticMesh =
            Component->GetStaticMesh();

        if (IsValid(StaticMesh))
        {
            Detail.MeshName =
                StaticMesh->GetName();

            Detail.MeshPath =
                StaticMesh->GetPathName();

            // Asset configuration only; does NOT prove that
            // Nanite rendered this component.
            Detail.NaniteConfigured =
                MakeNullableBoolean(
                    StaticMesh->IsNaniteEnabled()
                );

            Detail.HasValidNaniteData =
                MakeNullableBoolean(
                    StaticMesh->HasValidNaniteData()
                );
        }
        else
        {
            AddWarning(
                Warnings,
                TEXT("FOLIAGE_MESH_QUERY_FAILED"),
                FString::Printf(
                    TEXT("%s: static mesh resolved to null"),
                    *Component->GetName()
                )
            );
        }

        // World-space bounds (UE units = cm, converted here).
        const FBoxSphereBounds Bounds =
            Component->GetBounds();

        Detail.BoundsSizeMeters =
            TASelectedActorPrivate::UUToMeters(
                Bounds.BoxExtent * 2.0
            );

        // Instance counts. The three kinds are NEVER summed:
        // they measure different things.
        if (TASelectedActorPrivate::IsPCGProceduralISMComponent(
                Component))
        {
            Detail.ProceduralInstanceCount =
                MakeNullableInt32(
                    TASelectedActorPrivate::
                        GetPCGProceduralInstanceCount(
                            const_cast<UStaticMeshComponent*>(
                                Component
                            )
                        )
                );
        }
        else if (const UInstancedStaticMeshComponent* ISM =
                     Cast<UInstancedStaticMeshComponent>(
                         Component))
        {
            Detail.LogicalInstanceCount =
                MakeNullableInt32(
                    ISM->GetInstanceCount()
                );

            Detail.RenderInstanceCount =
                MakeNullableInt32(
                    ISM->GetNumRenderInstances()
                );
        }

        Detail.Culling =
            BuildCulling(Component, Warnings);

        Detail.Lod =
            BuildLOD(Component, StaticMesh, Warnings);

        BuildMaterials(Component, Detail, Warnings);

        return Detail;
    }


    // --------------------------------------------------
    // Bucket helpers
    // --------------------------------------------------

    // Display-ordering value only, NOT a performance ranking.
    // Precedence: procedural -> render -> logical.
    // First non-null value (not first non-zero).
    static int32 GetInstanceRankingValue(
        const FTASceneFoliageComponent& Component,
        FString& OutSource)
    {
        if (Component.ProceduralInstanceCount.bHasValue)
        {
            OutSource = TEXT("procedural");
            return Component.ProceduralInstanceCount.Value;
        }

        if (Component.RenderInstanceCount.bHasValue)
        {
            OutSource = TEXT("render");
            return Component.RenderInstanceCount.Value;
        }

        if (Component.LogicalInstanceCount.bHasValue)
        {
            OutSource = TEXT("logical");
            return Component.LogicalInstanceCount.Value;
        }

        OutSource = TEXT("none");
        return 0;
    }


    // LOD 0 triangle count as sort key; -1 = unavailable
    // (excluded from topByLOD0TriangleCount).
    static int64 GetLOD0TriangleSortKey(
        const FTASceneFoliageComponent& Component)
    {
        if (Component.Lod.Lods.Num() > 0 &&
            Component.Lod.Lods[0].TriangleCount.bHasValue)
        {
            return Component.Lod.Lods[0]
                .TriangleCount.Value;
        }

        return -1;
    }


    // Fully deterministic tiebreak for equal sort keys.
    static bool ComponentNameLess(
        const FTASceneFoliageComponent& A,
        const FTASceneFoliageComponent& B)
    {
        if (A.ActorLabel != B.ActorLabel)
        {
            return A.ActorLabel < B.ActorLabel;
        }

        if (A.ComponentName != B.ComponentName)
        {
            return A.ComponentName < B.ComponentName;
        }

        return A.ActorClass < B.ActorClass;
    }


    static FTASceneFoliageBucketEntry BuildBucketEntry(
        const FTASceneFoliageComponent& Detail)
    {
        FTASceneFoliageBucketEntry Entry;

        Entry.ActorLabel = Detail.ActorLabel;

        Entry.ActorClass = Detail.ActorClass;

        Entry.ComponentName = Detail.ComponentName;

        Entry.ComponentClass = Detail.ComponentClass;

        Entry.SourceCategory = Detail.SourceCategory;

        Entry.InstanceComponentType =
            Detail.InstanceComponentType;

        Entry.MeshName = Detail.MeshName;

        Entry.Mobility = Detail.Mobility;

        Entry.CastShadow = Detail.CastShadow;

        Entry.InstanceRankingValue =
            GetInstanceRankingValue(
                Detail,
                Entry.InstanceRankingSource
            );

        Entry.NaniteConfigured =
            Detail.NaniteConfigured;

        Entry.MaterialFeatures =
            Detail.MaterialFeatures;

        if (GetLOD0TriangleSortKey(Detail) >= 0)
        {
            Entry.Lod0TriangleCount =
                MakeNullableInt32(
                    Detail.Lod.Lods[0]
                        .TriangleCount.Value
                );
        }

        Entry.FiniteEndCullDistance =
            Detail.Culling.FiniteEndCullDistance;

        Entry.EndCullDistanceMeters =
            Detail.Culling.EndCullDistanceMeters;

        return Entry;
    }


    static TArray<FTASceneFoliageBucketEntry>
    IndicesToEntries(
        const TArray<int32>& Indices,
        const TArray<FTASceneFoliageComponent>& All)
    {
        TArray<FTASceneFoliageBucketEntry> Entries;

        Entries.Reserve(Indices.Num());

        for (int32 Index : Indices)
        {
            Entries.Add(
                BuildBucketEntry(All[Index])
            );
        }

        return Entries;
    }


    static void CapBucket(
        TArray<int32>& Indices,
        bool& bOutTruncated)
    {
        if (Indices.Num() > MaxFoliageBucketEntries)
        {
            Indices.SetNum(MaxFoliageBucketEntries);
            bOutTruncated = true;
        }
    }
}


FTASceneFoliageRenderResult
UTASceneRenderToolset::GetFoliageRenderSummary()
{
    using namespace TASceneFoliagePrivate;

    FTASceneFoliageRenderResult Result;


    // --------------------------------------------------
    // Editor / World
    // --------------------------------------------------

    if (!GEditor)
    {
        Result.Message = TEXT("GEditor is unavailable.");
        return Result;
    }

    UWorld* World = GEditor->GetEditorWorldContext(false).World();

    if (!World)
    {
        Result.Message = TEXT("Editor World is unavailable.");
        return Result;
    }


    // --------------------------------------------------
    // Context
    // --------------------------------------------------

    Result.SchemaVersion = 2;

    if (World->GetPackage())
    {
        Result.Context.LevelPackage =
            World->GetPackage()->GetName();
    }

    Result.Context.WorldName = World->GetName();

    Result.Context.NaniteEnabled =
        TASceneRenderSummaryPrivate::GetCVarInt(
            TEXT("r.Nanite")
        ) > 0;

    Result.Context.VirtualShadowMapsEnabled =
        TASceneRenderSummaryPrivate::GetCVarInt(
            TEXT("r.Shadow.Virtual.Enable")
        ) > 0;

    {
        FString FeatureLevelName;

        GetFeatureLevelName(
            GMaxRHIFeatureLevel,
            FeatureLevelName
        );

        Result.Context.FeatureLevel =
            FeatureLevelName;
    }

    Result.Context.ShaderPlatform =
        GEditor
            ->GetActiveShaderPlatformFriendlyName()
            .ToString();


    // --------------------------------------------------
    // Semantics (fixed text)
    // --------------------------------------------------

    Result.Semantics.InstanceCount =
        TEXT(
            "Instance counts are loaded-scene population facts, "
            "not current-frame visible instance counts. "
            "They do not prove visibility or rendering "
            "workload at capture time."
        );

    Result.Semantics.NaniteConfigured =
        TEXT(
            "naniteConfigured reflects asset configuration "
            "(StaticMesh->IsNaniteEnabled()); it does not prove "
            "that Nanite rendered this component."
        );

    Result.Semantics.CullDistance =
        TEXT(
            "Cull distance values are component configuration "
            "facts. They do not prove the renderer culled "
            "anything. EndCullDistance <= 0 means the feature "
            "is disabled (UE 5.8.1: 0 disables)."
        );

    Result.Semantics.Lod =
        TEXT(
            "LOD data is asset configuration only (LOD count, "
            "per-LOD triangles / vertices / screen size). "
            "currentFrameLOD is intentionally always null: "
            "this tool does not read current-frame LOD state."
        );

    Result.Semantics.MaterialFeatures =
        TEXT(
            "Material flags (masked / twoSided / "
            "worldPositionOffset) are material property facts. "
            "They do not by themselves prove any rendering "
            "cost."
        );

    Result.Semantics.Bounds =
        TEXT(
            "Bounds size is a spatial fact. "
            "Large bounds do not by themselves prove poor "
            "culling or high GPU cost."
        );

    Result.Semantics.InstanceRanking =
        TEXT(
            "instanceRankingValue is a display-ordering value "
            "(first non-null of procedural, render, logical "
            "instance counts). It is not a performance ranking."
        );

    Result.Semantics.Buckets =
        TEXT(
            "candidateBuckets are truncated representative "
            "samples (Top 20 per bucket). They must not be "
            "used to infer exact population proportions."
        );


    // --------------------------------------------------
    // Scene traversal (single pass)
    // --------------------------------------------------

    TArray<FTASceneFoliageComponent> AllComponents;
    TSet<FString> UniqueMeshPaths;
    TMap<FString, int32> UnsupportedIsmTypeCounts;
    int32 UncategorizedIsmFamilyCount = 0;

    for (TActorIterator<AActor> It(World); It; ++It)
    {
        AActor* Actor = *It;

        if (!IsValid(Actor) || Actor->IsTemplate())
        {
            continue;
        }

        TInlineComponentArray<UActorComponent*> Components;
        Actor->GetComponents(Components);

        for (UActorComponent* ActorComponent : Components)
        {
            if (!IsValid(ActorComponent))
            {
                continue;
            }

            UStaticMeshComponent* StaticMeshComponent =
                Cast<UStaticMeshComponent>(ActorComponent);

            if (!StaticMeshComponent)
            {
                continue;
            }

            // Category detection (class-based, no name
            // heuristics).
            const FString SourceCategory =
                GetSourceCategory(StaticMeshComponent);

            if (SourceCategory.IsEmpty())
            {
                // ISM-family components outside the three foliage
                // categories: background scan fact only, NOT
                // foliage population. Counted solely in
                // uncategorizedISMFamilyComponentCount.
                if (StaticMeshComponent->IsA(
                        UInstancedStaticMeshComponent::
                            StaticClass()))
                {
                    ++UncategorizedIsmFamilyCount;

                    ++UnsupportedIsmTypeCounts.FindOrAdd(
                        StaticMeshComponent
                            ->GetClass()
                            ->GetName()
                    );
                }

                continue;
            }

            FTASceneFoliageComponent Detail =
                BuildComponentDetail(
                    Actor,
                    StaticMeshComponent,
                    SourceCategory,
                    Result.Warnings
                );

            if (!Detail.MeshPath.IsEmpty())
            {
                UniqueMeshPaths.Add(Detail.MeshPath);
            }

            AllComponents.Add(MoveTemp(Detail));
        }
    }

    Result.ComponentsScanned = AllComponents.Num();


    // --------------------------------------------------
    // Summary (based on the FULL scan, never truncated)
    // --------------------------------------------------

    Result.Summary.UncategorizedISMFamilyComponentCount =
        UncategorizedIsmFamilyCount;

    Result.Summary.UniqueMeshCount = UniqueMeshPaths.Num();

    for (const FTASceneFoliageComponent& Detail :
         AllComponents)
    {
        ++Result.Summary.FoliageComponentCount;

        if (Detail.SourceCategory == TEXT("LandscapeGrass"))
        {
            ++Result.Summary.LandscapeGrassComponentCount;
        }
        else if (Detail.SourceCategory == TEXT("Foliage"))
        {
            ++Result.Summary.FoliageInstancedComponentCount;
        }
        else if (Detail.SourceCategory ==
                 TEXT("PCGProceduralISM"))
        {
            ++Result.Summary.PcgProceduralIsmComponentCount;
        }

        // Categorized components by instance component type.
        if (Detail.InstanceComponentType == TEXT("ISM"))
        {
            ++Result.Summary.IsmComponentCount;
        }
        else if (Detail.InstanceComponentType == TEXT("HISM"))
        {
            ++Result.Summary.HismComponentCount;
        }
        else
        {
            ++Result.Summary.OtherInstanceComponentCount;
        }

        if (Detail.CastShadow)
        {
            ++Result.Summary.ShadowCastingComponentCount;
        }

        // Same口径 as the shadow tool: null ("no mesh asset")
        // counts as not Nanite-configured.
        if (Detail.NaniteConfigured.bHasValue &&
            Detail.NaniteConfigured.Value)
        {
            ++Result.Summary.NaniteConfiguredComponentCount;
        }
        else
        {
            ++Result.Summary.NonNaniteConfiguredComponentCount;
        }

        if (Detail.MaterialFeatures.AnyMasked)
        {
            ++Result.Summary.MaskedComponentCount;
        }

        if (Detail.MaterialFeatures.AnyTwoSided)
        {
            ++Result.Summary.TwoSidedComponentCount;
        }

        if (Detail.MaterialFeatures.AnyWPO)
        {
            ++Result.Summary.WpoComponentCount;
        }

        if (Detail.MaterialFeatures.AnyMasked &&
            Detail.MaterialFeatures.AnyTwoSided &&
            Detail.MaterialFeatures.AnyWPO)
        {
            ++Result.Summary
                .MaskedTwoSidedWpoComponentCount;
        }

        if (Detail.LogicalInstanceCount.bHasValue)
        {
            Result.Summary.TotalLogicalInstances +=
                Detail.LogicalInstanceCount.Value;
        }

        if (Detail.RenderInstanceCount.bHasValue)
        {
            Result.Summary.TotalRenderInstances +=
                Detail.RenderInstanceCount.Value;
        }

        if (Detail.ProceduralInstanceCount.bHasValue)
        {
            Result.Summary.TotalProceduralInstances +=
                Detail.ProceduralInstanceCount.Value;
        }

        // Counted only when confirmed; null is excluded
        // from both counters.
        if (Detail.Culling.FiniteEndCullDistance.bHasValue)
        {
            if (Detail.Culling.FiniteEndCullDistance.Value)
            {
                ++Result.Summary
                    .ComponentsWithFiniteCullDistance;
            }
            else
            {
                ++Result.Summary
                    .ComponentsWithoutFiniteCullDistance;
            }
        }
    }


    // --------------------------------------------------
    // Candidate buckets (deterministic, capped)
    // --------------------------------------------------

    // topByInstanceCount: instanceRankingValue desc.
    {
        TArray<int32> Indices;

        Indices.Reserve(AllComponents.Num());

        for (int32 Index = 0;
             Index < AllComponents.Num();
             ++Index)
        {
            Indices.Add(Index);
        }

        Indices.Sort(
            [&AllComponents](
                int32 IndexA,
                int32 IndexB)
            {
                const FTASceneFoliageComponent& A =
                    AllComponents[IndexA];

                const FTASceneFoliageComponent& B =
                    AllComponents[IndexB];

                FString SourceA;
                FString SourceB;

                const int32 ValueA =
                    GetInstanceRankingValue(A, SourceA);

                const int32 ValueB =
                    GetInstanceRankingValue(B, SourceB);

                if (ValueA != ValueB)
                {
                    return ValueA > ValueB;
                }

                return ComponentNameLess(A, B);
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.TopByInstanceCount =
            IndicesToEntries(Indices, AllComponents);
    }

    // topByLOD0TriangleCount: LOD 0 triangle count desc;
    // components without a valid LOD 0 count are excluded.
    {
        TArray<int32> Indices;

        Indices.Reserve(AllComponents.Num());

        for (int32 Index = 0;
             Index < AllComponents.Num();
             ++Index)
        {
            if (GetLOD0TriangleSortKey(
                    AllComponents[Index]) >= 0)
            {
                Indices.Add(Index);
            }
        }

        Indices.Sort(
            [&AllComponents](
                int32 IndexA,
                int32 IndexB)
            {
                const int64 KeyA =
                    GetLOD0TriangleSortKey(
                        AllComponents[IndexA]
                    );

                const int64 KeyB =
                    GetLOD0TriangleSortKey(
                        AllComponents[IndexB]
                    );

                if (KeyA != KeyB)
                {
                    return KeyA > KeyB;
                }

                return ComponentNameLess(
                    AllComponents[IndexA],
                    AllComponents[IndexB]
                );
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.TopByLOD0TriangleCount =
            IndicesToEntries(Indices, AllComponents);
    }

    // Filter buckets: alpha order, capped.
    auto BuildFilterBucket =
        [&](
            const TFunctionRef<
                bool(const FTASceneFoliageComponent&)>&
                Predicate,
            TArray<FTASceneFoliageBucketEntry>& OutBucket)
        {
            TArray<int32> Indices;

            Indices.Reserve(AllComponents.Num());

            for (int32 Index = 0;
                 Index < AllComponents.Num();
                 ++Index)
            {
                if (Predicate(AllComponents[Index]))
                {
                    Indices.Add(Index);
                }
            }

            Indices.Sort(
                [&AllComponents](
                    int32 IndexA,
                    int32 IndexB)
                {
                    return ComponentNameLess(
                        AllComponents[IndexA],
                        AllComponents[IndexB]
                    );
                }
            );

            CapBucket(
                Indices,
                Result.CandidateBucketsTruncated
            );

            OutBucket =
                IndicesToEntries(Indices, AllComponents);
        };

    BuildFilterBucket(
        [](const FTASceneFoliageComponent& C)
        {
            return C.MaterialFeatures.AnyMasked;
        },
        Result.CandidateBuckets.MaskedComponents
    );

    BuildFilterBucket(
        [](const FTASceneFoliageComponent& C)
        {
            return C.MaterialFeatures.AnyTwoSided;
        },
        Result.CandidateBuckets.TwoSidedComponents
    );

    BuildFilterBucket(
        [](const FTASceneFoliageComponent& C)
        {
            return C.MaterialFeatures.AnyWPO;
        },
        Result.CandidateBuckets.WpoComponents
    );

    BuildFilterBucket(
        [](const FTASceneFoliageComponent& C)
        {
            return C.MaterialFeatures.AnyMasked &&
                C.MaterialFeatures.AnyTwoSided &&
                C.MaterialFeatures.AnyWPO;
        },
        Result.CandidateBuckets.MaskedTwoSidedWpoComponents
    );

    BuildFilterBucket(
        [](const FTASceneFoliageComponent& C)
        {
            return C.CastShadow;
        },
        Result.CandidateBuckets.ShadowCasters
    );

    // Same口径 as the shadow tool: null ("no mesh asset")
    // counts as not Nanite-configured.
    BuildFilterBucket(
        [](const FTASceneFoliageComponent& C)
        {
            return !(C.NaniteConfigured.bHasValue &&
                     C.NaniteConfigured.Value);
        },
        Result.CandidateBuckets.NonNaniteComponents
    );

    // Only CONFIRMED no-finite-end-cull-distance components.
    // null (no API / query failed) is excluded: null is not
    // infinite.
    BuildFilterBucket(
        [](const FTASceneFoliageComponent& C)
        {
            return C.Culling.FiniteEndCullDistance.bHasValue &&
                !C.Culling.FiniteEndCullDistance.Value;
        },
        Result.CandidateBuckets.NoFiniteCullDistance
    );


    // --------------------------------------------------
    // Details (sorted, capped) + truncation flags
    // --------------------------------------------------

    TArray<FTASceneFoliageComponent> SortedDetails =
        AllComponents;

    SortedDetails.Sort(
        [](const FTASceneFoliageComponent& A,
           const FTASceneFoliageComponent& B)
        {
            return ComponentNameLess(A, B);
        }
    );

    Result.ComponentDetailsTruncated =
        SortedDetails.Num() > MaxFoliageDetailsHardLimit;

    if (Result.ComponentDetailsTruncated)
    {
        SortedDetails.SetNum(MaxFoliageDetailsHardLimit);
    }

    Result.Components.Details =
        MoveTemp(SortedDetails);


    // --------------------------------------------------
    // Unsupported ISM-family warnings (non-fatal)
    // --------------------------------------------------

    {
        TArray<FString> UnsupportedTypeNames;

        UnsupportedIsmTypeCounts.GetKeys(
            UnsupportedTypeNames
        );

        UnsupportedTypeNames.Sort();

        for (const FString& TypeName : UnsupportedTypeNames)
        {
            AddWarning(
                Result.Warnings,
                TEXT("UNSUPPORTED_FOLIAGE_COMPONENT_TYPE"),
                FString::Printf(
                    TEXT(
                        "%s x %d ISM-family component(s) "
                        "outside the three foliage categories "
                        "(scanned, not categorized; not counted "
                        "in foliageComponentCount / "
                        "ismComponentCount / hismComponentCount "
                        "/ otherInstanceComponentCount; counted "
                        "only in "
                        "uncategorizedISMFamilyComponentCount)"
                    ),
                    *TypeName,
                    UnsupportedIsmTypeCounts[TypeName]
                )
            );
        }
    }


    // --------------------------------------------------
    // Success
    // --------------------------------------------------

    Result.bSuccess = true;

    Result.Message =
        FString::Printf(
            TEXT(
                "Foliage render summary collected: "
                "%d categorized component(s), "
                "%d unique mesh(es), "
                "%d ISM / %d HISM / %d Other, "
                "%d uncategorized ISM-family component(s)."
            ),
            Result.Summary.FoliageComponentCount,
            Result.Summary.UniqueMeshCount,
            Result.Summary.IsmComponentCount,
            Result.Summary.HismComponentCount,
            Result.Summary.OtherInstanceComponentCount,
            Result.Summary.UncategorizedISMFamilyComponentCount
        );

    return Result;
}


// --------------------------------------------------------------
// GetBasePassRenderSummary()
//
// Loaded-scene BasePass-relevant configuration candidates only.
// No RenderDoc facts, no current-frame BasePass participants,
// no performance verdicts.
// --------------------------------------------------------------

namespace TABasePassPrivate
{
    // Per-bucket entry cap (default Top 20; hard limit per spec = 32).
    static constexpr int32 MaxBasePassBucketEntries = 20;

    // Hard limit for component-detail representation (spec "最多 32").
    static constexpr int32 MaxBasePassDetailsHardLimit = 32;


    // Local nullable helpers (same pattern as the foliage
    // namespace; shadow is frozen, foliage is not touched).
    static FTANullableBoolean MakeNullableBoolean(bool bValue)
    {
        FTANullableBoolean Result;
        Result.bHasValue = true;
        Result.Value = bValue;
        return Result;
    }


    static FTANullableInt32 MakeNullableInt32(int32 Value)
    {
        FTANullableInt32 Result;
        Result.bHasValue = true;
        Result.Value = Value;
        return Result;
    }


    static void AddWarning(
        TArray<FString>& Warnings,
        const TCHAR* Code,
        const FString& Detail)
    {
        Warnings.Add(
            FString::Printf(
                TEXT("%s: %s"),
                Code,
                *Detail
            )
        );
    }


    // --------------------------------------------------
    // Component category (most-derived, mutually exclusive,
    // class checks only — never name-string heuristics)
    // --------------------------------------------------

    // "LandscapeGrass" | "Foliage" | "PCGProceduralISM" |
    // "HISM" | "ISM" | "SkeletalMesh" | "StaticMesh" |
    // "OtherMesh"
    static FString GetComponentCategory(
        const UMeshComponent* Component)
    {
        if (!Component || !Component->GetClass())
        {
            return TEXT("OtherMesh");
        }

        // Reuses the verified foliage class lookup (FindObject +
        // IsA; PCG's header is private, so no name-string checks).
        if (const UClass* GrassClass =
                TASceneFoliagePrivate::FindFoliageClass(
                    TEXT(
                        "/Script/Foliage."
                        "GrassInstancedStaticMeshComponent"
                    )))
        {
            if (Component->IsA(GrassClass))
            {
                return TEXT("LandscapeGrass");
            }
        }

        if (const UClass* FoliageClass =
                TASceneFoliagePrivate::FindFoliageClass(
                    TEXT(
                        "/Script/Foliage."
                        "FoliageInstancedStaticMeshComponent"
                    )))
        {
            if (Component->IsA(FoliageClass))
            {
                return TEXT("Foliage");
            }
        }

        if (const UClass* PcgClass =
                TASceneFoliagePrivate::FindFoliageClass(
                    TEXT("/Script/PCG.PCGProceduralISMComponent")
                ))
        {
            if (Component->IsA(PcgClass))
            {
                return TEXT("PCGProceduralISM");
            }
        }

        // Remaining engine classes: most-derived first.
        if (Cast<UHierarchicalInstancedStaticMeshComponent>(
                Component))
        {
            return TEXT("HISM");
        }

        if (Cast<UInstancedStaticMeshComponent>(Component))
        {
            return TEXT("ISM");
        }

        if (Cast<USkeletalMeshComponent>(Component))
        {
            return TEXT("SkeletalMesh");
        }

        if (Cast<UStaticMeshComponent>(Component))
        {
            return TEXT("StaticMesh");
        }

        return TEXT("OtherMesh");
    }


    // --------------------------------------------------
    // Material facts (per slot; no texture queries)
    // --------------------------------------------------

    // Base UMaterial's MaterialDomain property, resolved through
    // GetMaterial(). Returns false when the base material cannot
    // be resolved (never guessed). OutString uses the engine's
    // MaterialDomainString(), i.e. the RAW enum name like
    // "MD_Surface" — same口径 as GetMaterialRenderInfo().
    // OutDomain carries the enum value for value-based checks.
    static bool ResolveMaterialDomain(
        const UMaterialInterface* Material,
        FString& OutString,
        EMaterialDomain& OutDomain)
    {
        OutString = TEXT("");
        OutDomain = MD_MAX;

        if (!IsValid(Material))
        {
            return false;
        }

        const UMaterial* BaseMaterial =
            Material->GetMaterial();

        if (!IsValid(BaseMaterial))
        {
            return false;
        }

        OutDomain =
            BaseMaterial->MaterialDomain.GetValue();

        OutString =
            MaterialDomainString(OutDomain);

        return true;
    }


    static void BuildMaterials(
        const UMeshComponent* Component,
        FTABasePassComponentDetail& Detail,
        TArray<FString>& Warnings,
        TSet<FString>& UniqueMaterialPaths)
    {
        Detail.MaterialFeatures.MaterialSlotCount =
            Component->GetNumMaterials();

        // AnySingleLayerWater stays null until at least one
        // material slot could be queried (null = unknown, never
        // guessed).
        Detail.MaterialFeatures.AnySingleLayerWater =
            FTANullableBoolean();

        for (int32 SlotIndex = 0;
             SlotIndex < Detail.MaterialFeatures.MaterialSlotCount;
             ++SlotIndex)
        {
            const UMaterialInterface* Material =
                Component->GetMaterial(SlotIndex);

            if (!IsValid(Material))
            {
                // Defensive: indices below GetNumMaterials()
                // should always resolve.
                AddWarning(
                    Warnings,
                    TEXT("BASEPASS_MATERIAL_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: material slot %d of %d "
                            "resolved to null"
                        ),
                        *Component->GetName(),
                        SlotIndex,
                        Detail.MaterialFeatures.MaterialSlotCount
                    )
                );

                continue;
            }

            // Unique identity: stable asset path, never the
            // display name. Unresolvable materials never enter
            // the unique set.
            UniqueMaterialPaths.Add(Material->GetPathName());

            // Shared口径 with the material / foliage / shadow
            // tools: Masked = BlendMode == BLEND_Masked exactly.
            const TAMaterialPrivate::FTAMaterialFeatureFlags
                Flags =
                    TAMaterialPrivate::GetMaterialFeatureFlags(
                        Material
                    );

            const EBlendMode BlendMode =
                Material->GetBlendMode();

            FString Domain;
            EMaterialDomain DomainValue = MD_MAX;

            const bool bHasDomain =
                ResolveMaterialDomain(
                    Material,
                    Domain,
                    DomainValue
                );

            // Value-based check (never a localized-string
            // comparison).
            const bool bSurface =
                bHasDomain &&
                (DomainValue == MD_Surface);

            const bool bTranslucent =
                IsTranslucentBlendMode(BlendMode);

            FTABasePassMaterialInfo Info;

            Info.SlotIndex = SlotIndex;

            Info.MaterialName =
                Material->GetName();

            Info.MaterialDomain = Domain;

            Info.BlendMode =
                TAMaterialPrivate::GetBlendModeString(
                    BlendMode
                );

            Info.Masked = Flags.Masked;

            Info.TwoSided = Flags.TwoSided;

            Info.UsesWorldPositionOffset =
                Flags.UsesWorldPositionOffset;

            // Verified UE 5.8.1 API:
            // UMaterialInterface::GetShadingModels() +
            // FMaterialShadingModelField::HasShadingModel().
            Info.HasSingleLayerWaterShadingModel =
                MakeNullableBoolean(
                    Material
                        ->GetShadingModels()
                        .HasShadingModel(
                            MSM_SingleLayerWater
                        )
                );

            if (bSurface)
            {
                ++Detail.MaterialFeatures
                    .SurfaceMaterialCount;
            }

            if (BlendMode == BLEND_Opaque)
            {
                ++Detail.MaterialFeatures
                    .OpaqueMaterialCount;
            }

            if (Flags.Masked)
            {
                ++Detail.MaterialFeatures
                    .MaskedMaterialCount;

                Detail.MaterialFeatures.AnyMasked = true;
            }

            if (bTranslucent)
            {
                ++Detail.MaterialFeatures
                    .TranslucentMaterialCount;

                Detail.MaterialFeatures
                    .AnyTranslucent = true;
            }

            if (Flags.TwoSided)
            {
                ++Detail.MaterialFeatures
                    .TwoSidedMaterialCount;

                Detail.MaterialFeatures.AnyTwoSided = true;
            }

            if (Flags.UsesWorldPositionOffset)
            {
                ++Detail.MaterialFeatures
                    .WpoMaterialCount;

                Detail.MaterialFeatures.AnyWPO = true;
            }

            if (bSurface &&
                (Info.BlendMode == TEXT("Opaque") ||
                 Info.BlendMode == TEXT("Masked")))
            {
                Detail.MaterialFeatures
                    .AnyOpaqueOrMaskedSurface = true;
            }

            if (bSurface && Info.BlendMode == TEXT("Opaque"))
            {
                Detail.MaterialFeatures.AnyOpaque = true;
            }

            // Surface-gated relevance flags (anyMasked /
            // anyOpaque above are domain-agnostic material
            // flags).
            if (bSurface && BlendMode == BLEND_Opaque)
            {
                Detail.BasePassRelevance
                    .HasSurfaceOpaqueMaterial = true;
            }

            if (bSurface && Flags.Masked)
            {
                Detail.BasePassRelevance
                    .HasSurfaceMaskedMaterial = true;
            }

            if (Info.HasSingleLayerWaterShadingModel.bHasValue)
            {
                if (!Detail.MaterialFeatures
                         .AnySingleLayerWater.bHasValue)
                {
                    Detail.MaterialFeatures
                        .AnySingleLayerWater =
                            MakeNullableBoolean(false);
                }

                if (Info.HasSingleLayerWaterShadingModel.Value)
                {
                    Detail.MaterialFeatures
                        .AnySingleLayerWater.Value = true;
                }
            }

            Detail.Materials.Add(MoveTemp(Info));
        }
    }


    // --------------------------------------------------
    // Component detail builder
    // --------------------------------------------------

    static FTABasePassComponentDetail BuildComponentDetail(
        const AActor* Actor,
        const UMeshComponent* Component,
        TArray<FString>& Warnings,
        TSet<FString>& UniqueMeshPaths,
        TSet<FString>& UniqueMaterialPaths)
    {
        FTABasePassComponentDetail Detail;

        Detail.ActorLabel = Actor->GetActorLabel();

        Detail.ActorClass = Actor->GetClass()
            ? Actor->GetClass()->GetPathName()
            : TEXT("");

        Detail.ComponentName = Component->GetName();

        Detail.ComponentClass = Component->GetClass()
            ? Component->GetClass()->GetPathName()
            : TEXT("");

        Detail.ComponentCategory =
            GetComponentCategory(Component);

        Detail.Mobility =
            TASelectedActorPrivate::MobilityToString(
                Component->Mobility
            );

        Detail.Registered = Component->IsRegistered();

        Detail.Visible = Component->IsVisible();

        Detail.HiddenInGame = Component->bHiddenInGame;

        Detail.CastShadow = Component->CastShadow;

        // Configuration bit only (never PrePass participation).
        Detail.RenderInDepthPass =
            MakeNullableBoolean(
                Component->bRenderInDepthPass
            );

        // ------------------------------------------------
        // Mesh asset (per mesh family)
        // ------------------------------------------------

        UStaticMesh* StaticMesh = nullptr;
        USkeletalMesh* SkeletalMesh = nullptr;

        if (const USkeletalMeshComponent* SkelComponent =
                Cast<USkeletalMeshComponent>(Component))
        {
            SkeletalMesh =
                SkelComponent->GetSkeletalMeshAsset();

            if (!IsValid(SkeletalMesh))
            {
                AddWarning(
                    Warnings,
                    TEXT("BASEPASS_SKELETAL_MESH_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: skeletal mesh asset "
                            "resolved to null"
                        ),
                        *Component->GetName()
                    )
                );
            }
        }
        else if (const UStaticMeshComponent* SMC =
                     Cast<UStaticMeshComponent>(Component))
        {
            StaticMesh = SMC->GetStaticMesh();

            if (!IsValid(StaticMesh))
            {
                AddWarning(
                    Warnings,
                    TEXT("BASEPASS_MESH_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: static mesh resolved to null"
                        ),
                        *Component->GetName()
                    )
                );
            }
        }
        // OtherMesh: no mesh asset query; MeshName stays "".

        if (IsValid(StaticMesh))
        {
            Detail.MeshName = StaticMesh->GetName();
            Detail.MeshPath = StaticMesh->GetPathName();

            // Unique identity: stable asset path. Null meshes
            // never enter the unique set.
            UniqueMeshPaths.Add(StaticMesh->GetPathName());
        }
        else if (IsValid(SkeletalMesh))
        {
            Detail.MeshName = SkeletalMesh->GetName();
            Detail.MeshPath = SkeletalMesh->GetPathName();

            UniqueMeshPaths.Add(SkeletalMesh->GetPathName());
        }

        // ------------------------------------------------
        // Nanite tri-state (asset configuration only).
        //
        // Only StaticMesh assets carry Nanite semantics.
        // Skeletal / other mesh / no mesh asset => null =>
        // naniteUnknown, NOT "non-Nanite".
        // ------------------------------------------------

        if (IsValid(StaticMesh))
        {
            Detail.NaniteConfigured =
                MakeNullableBoolean(
                    StaticMesh->IsNaniteEnabled()
                );

            Detail.HasValidNaniteData =
                MakeNullableBoolean(
                    StaticMesh->HasValidNaniteData()
                );
        }

        // ------------------------------------------------
        // LOD 0 triangle count (same口径 as the foliage
        // tool: asset GetNumTriangles(0), never multiplied
        // by instance count).
        // ------------------------------------------------

        if (IsValid(StaticMesh))
        {
            const FStaticMeshRenderData* RenderData =
                StaticMesh->GetRenderData();

            if (!RenderData)
            {
                AddWarning(
                    Warnings,
                    TEXT("BASEPASS_LOD_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: mesh %s has no render data; "
                            "lod0TriangleCount stays null"
                        ),
                        *Component->GetName(),
                        *StaticMesh->GetName()
                    )
                );
            }
            else
            {
                Detail.Lod0TriangleCount =
                    MakeNullableInt32(
                        StaticMesh->GetNumTriangles(0)
                    );
            }
        }

        // ------------------------------------------------
        // Bounds (UE units = cm, converted here)
        // ------------------------------------------------

        const FBoxSphereBounds Bounds =
            Component->GetBounds();

        Detail.BoundsSizeMeters =
            TASelectedActorPrivate::UUToMeters(
                Bounds.BoxExtent * 2.0
            );

        // ------------------------------------------------
        // Instance counts. The three kinds are NEVER summed.
        // ------------------------------------------------

        if (Detail.ComponentCategory ==
            TEXT("PCGProceduralISM"))
        {
            const UStaticMeshComponent* SMC =
                CastChecked<UStaticMeshComponent>(Component);

            if (SMC->FindFunction(
                    TEXT("GetNumInstances")) == nullptr)
            {
                AddWarning(
                    Warnings,
                    TEXT("BASEPASS_PCG_INSTANCE_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: PCG GetNumInstances function "
                            "not found; proceduralInstanceCount "
                            "stays null"
                        ),
                        *Component->GetName()
                    )
                );
            }
            else
            {
                Detail.ProceduralInstanceCount =
                    MakeNullableInt32(
                        TASelectedActorPrivate::
                            GetPCGProceduralInstanceCount(
                                const_cast<UStaticMeshComponent*>(
                                    SMC
                                )
                            )
                    );
            }
        }
        else if (const UInstancedStaticMeshComponent* ISM =
                     Cast<UInstancedStaticMeshComponent>(
                         Component))
        {
            Detail.LogicalInstanceCount =
                MakeNullableInt32(
                    ISM->GetInstanceCount()
                );

            Detail.RenderInstanceCount =
                MakeNullableInt32(
                    ISM->GetNumRenderInstances()
                );
        }

        // ------------------------------------------------
        // Materials + BasePass relevance
        // ------------------------------------------------

        BuildMaterials(
            Component,
            Detail,
            Warnings,
            UniqueMaterialPaths
        );

        // HasSurfaceOpaqueMaterial / HasSurfaceMaskedMaterial
        // were filled per-slot inside BuildMaterials (surface
        // gating needs the enum-value domain check).

        Detail.BasePassRelevance.RenderInMainPass =
            MakeNullableBoolean(
                Component->bRenderInMainPass
            );

        Detail.BasePassRelevance
            .HasSurfaceOpaqueOrMaskedMaterial =
                Detail.MaterialFeatures
                    .AnyOpaqueOrMaskedSurface;

        Detail.BasePassRelevance
            .HasTranslucentMaterial =
                Detail.MaterialFeatures.AnyTranslucent;

        // Gate: registered && visible &&
        // bRenderInMainPass != false &&
        // Surface Opaque/Masked material slot present.
        // Unknown / unavailable never passes the gate.
        const bool bGatePassed =
            Detail.Registered &&
            Detail.Visible &&
            Component->bRenderInMainPass &&
            Detail.MaterialFeatures
                .AnyOpaqueOrMaskedSurface;

        Detail.BasePassRelevance.ConfiguredMainPassCandidate =
            bGatePassed;

        if (!Detail.Registered)
        {
            Detail.BasePassRelevance.Basis.Add(
                TEXT("not registered")
            );
        }

        if (!Detail.Visible)
        {
            Detail.BasePassRelevance.Basis.Add(
                TEXT("not visible")
            );
        }

        if (!Component->bRenderInMainPass)
        {
            Detail.BasePassRelevance.Basis.Add(
                TEXT("bRenderInMainPass is false")
            );
        }

        if (!Detail.MaterialFeatures
                 .AnyOpaqueOrMaskedSurface)
        {
            Detail.BasePassRelevance.Basis.Add(
                TEXT(
                    "no surface opaque or masked "
                    "material slot"
                )
            );
        }

        if (bGatePassed)
        {
            Detail.BasePassRelevance.Basis.Add(
                TEXT(
                    "passes loaded-scene BasePass "
                    "configuration gate"
                )
            );
        }

        return Detail;
    }


    // --------------------------------------------------
    // Bucket helpers (deterministic, no composite score)
    // --------------------------------------------------

    // Display-ordering value only, NOT a performance ranking.
    // Precedence: procedural -> render -> logical.
    // First non-null value (not first non-zero).
    static int32 GetInstanceRankingValue(
        const FTABasePassComponentDetail& Component,
        FString& OutSource)
    {
        if (Component.ProceduralInstanceCount.bHasValue)
        {
            OutSource = TEXT("procedural");
            return Component.ProceduralInstanceCount.Value;
        }

        if (Component.RenderInstanceCount.bHasValue)
        {
            OutSource = TEXT("render");
            return Component.RenderInstanceCount.Value;
        }

        if (Component.LogicalInstanceCount.bHasValue)
        {
            OutSource = TEXT("logical");
            return Component.LogicalInstanceCount.Value;
        }

        OutSource = TEXT("none");
        return 0;
    }


    // LOD 0 triangle count as sort key; -1 = unavailable
    // (excluded from topByLOD0TriangleCount).
    static int64 GetLOD0TriangleSortKey(
        const FTABasePassComponentDetail& Component)
    {
        if (Component.Lod0TriangleCount.bHasValue)
        {
            return Component.Lod0TriangleCount.Value;
        }

        return -1;
    }


    // Geometric bounds diagonal in meters (pure spatial fact).
    static float GetBoundsDiagonalMeters(
        const FTABasePassComponentDetail& Component)
    {
        return Component.BoundsSizeMeters.Size();
    }


    // Fully deterministic tiebreak for equal sort keys.
    static bool ComponentNameLess(
        const FTABasePassComponentDetail& A,
        const FTABasePassComponentDetail& B)
    {
        if (A.ActorLabel != B.ActorLabel)
        {
            return A.ActorLabel < B.ActorLabel;
        }

        if (A.ComponentName != B.ComponentName)
        {
            return A.ComponentName < B.ComponentName;
        }

        return A.ActorClass < B.ActorClass;
    }


    static FTABasePassBucketEntry BuildBucketEntry(
        const FTABasePassComponentDetail& Detail)
    {
        FTABasePassBucketEntry Entry;

        Entry.ActorLabel = Detail.ActorLabel;

        Entry.ActorClass = Detail.ActorClass;

        Entry.ComponentName = Detail.ComponentName;

        Entry.ComponentClass = Detail.ComponentClass;

        Entry.ComponentCategory = Detail.ComponentCategory;

        Entry.MeshName = Detail.MeshName;

        Entry.Mobility = Detail.Mobility;

        Entry.Visible = Detail.Visible;

        Entry.Registered = Detail.Registered;

        Entry.CastShadow = Detail.CastShadow;

        Entry.RenderInMainPass =
            Detail.BasePassRelevance.RenderInMainPass;

        Entry.RenderInDepthPass =
            Detail.RenderInDepthPass;

        Entry.NaniteConfigured =
            Detail.NaniteConfigured;

        Entry.HasValidNaniteData =
            Detail.HasValidNaniteData;

        Entry.InstanceRankingValue =
            GetInstanceRankingValue(
                Detail,
                Entry.InstanceRankingSource
            );

        Entry.Lod0TriangleCount =
            Detail.Lod0TriangleCount;

        Entry.BoundsSizeMeters =
            Detail.BoundsSizeMeters;

        Entry.MaterialFeatures =
            Detail.MaterialFeatures;

        // Full gate facts (configuredMainPassCandidate,
        // renderInMainPass, surface flags, basis) so the 09.2
        // Builder does not need to re-derive them.
        Entry.BasePassRelevance =
            Detail.BasePassRelevance;

        return Entry;
    }


    static TArray<FTABasePassBucketEntry>
    IndicesToEntries(
        const TArray<int32>& Indices,
        const TArray<FTABasePassComponentDetail>& All)
    {
        TArray<FTABasePassBucketEntry> Entries;

        Entries.Reserve(Indices.Num());

        for (int32 Index : Indices)
        {
            Entries.Add(
                BuildBucketEntry(All[Index])
            );
        }

        return Entries;
    }


    static void CapBucket(
        TArray<int32>& Indices,
        bool& bOutTruncated)
    {
        if (Indices.Num() > MaxBasePassBucketEntries)
        {
            Indices.SetNum(MaxBasePassBucketEntries);
            bOutTruncated = true;
        }
    }
}


FTABasePassRenderResult
UTASceneRenderToolset::GetBasePassRenderSummary()
{
    using namespace TABasePassPrivate;

    FTABasePassRenderResult Result;


    // --------------------------------------------------
    // Editor / World
    // --------------------------------------------------

    if (!GEditor)
    {
        Result.Message = TEXT("GEditor is unavailable.");
        return Result;
    }

    UWorld* World = GEditor->GetEditorWorldContext(false).World();

    if (!World)
    {
        Result.Message = TEXT("Editor World is unavailable.");
        return Result;
    }


    // --------------------------------------------------
    // Context
    // --------------------------------------------------

    Result.SchemaVersion = 2;

    if (World->GetPackage())
    {
        Result.Context.LevelPackage =
            World->GetPackage()->GetName();
    }

    Result.Context.WorldName = World->GetName();

    Result.Context.NaniteEnabled =
        TASceneRenderSummaryPrivate::GetCVarInt(
            TEXT("r.Nanite")
        ) > 0;

    Result.Context.VirtualShadowMapsEnabled =
        TASceneRenderSummaryPrivate::GetCVarInt(
            TEXT("r.Shadow.Virtual.Enable")
        ) > 0;

    {
        FString FeatureLevelName;

        GetFeatureLevelName(
            GMaxRHIFeatureLevel,
            FeatureLevelName
        );

        Result.Context.FeatureLevel =
            FeatureLevelName;
    }

    Result.Context.ShaderPlatform =
        GEditor
            ->GetActiveShaderPlatformFriendlyName()
            .ToString();


    // --------------------------------------------------
    // Semantics (fixed text)
    // --------------------------------------------------

    Result.Semantics.ComponentCategory =
        TEXT(
            "componentCategory is the most-derived loaded "
            "class classification (LandscapeGrass, Foliage, "
            "PCGProceduralISM, HISM, ISM, SkeletalMesh, "
            "StaticMesh, OtherMesh). Categories are mutually "
            "exclusive and resolved through class checks only, "
            "never name strings."
        );

    Result.Semantics.ConfiguredMainPassCandidate =
        TEXT(
            "configuredMainPassCandidate reflects the "
            "loaded-scene configuration gate (registered, "
            "visible, bRenderInMainPass != false, at least one "
            "Surface Opaque or Masked material slot). It does "
            "not prove the component actually participated in "
            "BasePass at capture time."
        );

    Result.Semantics.RenderInMainPass =
        TEXT(
            "renderInMainPass is the primitive's "
            "bRenderInMainPass configuration bit. It does not "
            "prove that a draw was submitted."
        );

    Result.Semantics.RenderInDepthPass =
        TEXT(
            "renderInDepthPass is a component configuration "
            "fact. It does not prove current-frame PrePass or "
            "depth-pass draw submission."
        );

    Result.Semantics.CurrentFrameVisibility =
        TEXT(
            "Loaded-scene visibility and component visibility "
            "configuration do not prove current-frame camera "
            "visibility or draw submission."
        );

    Result.Semantics.Material =
        TEXT(
            "Opaque or Masked Surface material configuration "
            "is BasePass-relevant, but does not prove "
            "current-frame BasePass draw submission."
        );

    Result.Semantics.Lod =
        TEXT(
            "LOD data describes asset/component "
            "configuration. currentFrameLOD is unknown unless "
            "separately measured."
        );

    Result.Semantics.Lod0Triangles =
        TEXT(
            "LOD0 triangle count is an asset-level fact, not "
            "current-frame submitted, rasterized, or shaded "
            "triangle count."
        );

    Result.Semantics.InstanceCount =
        TEXT(
            "Instance counts are loaded-scene population facts, "
            "not current-frame visible instance counts. The "
            "three instance families (logical, render, "
            "procedural) measure different things and are "
            "never summed."
        );

    Result.Semantics.NaniteConfigured =
        TEXT(
            "naniteConfigured reflects asset configuration "
            "(StaticMesh->IsNaniteEnabled()). Components with "
            "no Nanite-capable semantics (skeletal, other mesh "
            "types, no mesh asset) are counted as "
            "naniteUnknown, not nonNanite. This does not prove "
            "that Nanite rendered this component."
        );

    Result.Semantics.MaterialDomain =
        TEXT(
            "materialDomain is the base UMaterial's "
            "MaterialDomain property, serialized as the raw "
            "enum name (e.g. MD_Surface, MD_DeferredDecal) — "
            "same口径 as GetMaterialRenderInfo(). It is empty "
            "when the base material cannot be resolved; the "
            "value is never guessed. BasePass relevance gating "
            "uses the enum value, never this string."
        );

    Result.Semantics.BlendMode =
        TEXT(
            "blendMode is the effective material blend mode "
            "(GetBlendMode()). masked is derived from "
            "blendMode == Masked exactly, matching the shared "
            "TAMaterialPrivate口径 used by the other tools."
        );

    Result.Semantics.Masked =
        TEXT(
            "masked is a material property fact (effective "
            "BlendMode == Masked). This alone does not prove "
            "alpha-testing cost or overdraw."
        );

    Result.Semantics.TwoSided =
        TEXT(
            "twoSided is a material property fact. It does not "
            "prove doubled raster cost."
        );

    Result.Semantics.WorldPositionOffset =
        TEXT(
            "usesWorldPositionOffset is a material property "
            "fact. It does not prove Velocity or VSM workload."
        );

    Result.Semantics.SingleLayerWater =
        TEXT(
            "hasSingleLayerWaterShadingModel reflects "
            "GetShadingModels().HasShadingModel("
            "MSM_SingleLayerWater). It is null when the "
            "material cannot be queried; it does not prove any "
            "rendering cost."
        );

    Result.Semantics.Bounds =
        TEXT(
            "Bounds size is a spatial fact. Large bounds do "
            "not by themselves prove poor culling or high GPU "
            "cost."
        );

    Result.Semantics.Buckets =
        TEXT(
            "candidateBuckets are truncated representative "
            "samples (Top 20 per bucket; detail hard cap 32). "
            "They must not be used to infer exact population "
            "proportions."
        );


    // --------------------------------------------------
    // Scene traversal (single pass over all UMeshComponent)
    // --------------------------------------------------

    TArray<FTABasePassComponentDetail> AllComponents;

    // Unique identities over the FULL scan (stable asset paths,
    // never display names; null meshes / unresolvable materials
    // never enter the sets).
    TSet<FString> UniqueMeshPaths;
    TSet<FString> UniqueMaterialPaths;

    for (TActorIterator<AActor> It(World); It; ++It)
    {
        AActor* Actor = *It;

        if (!IsValid(Actor) || Actor->IsTemplate())
        {
            continue;
        }

        TInlineComponentArray<UActorComponent*> Components;
        Actor->GetComponents(Components);

        for (UActorComponent* ActorComponent : Components)
        {
            if (!IsValid(ActorComponent))
            {
                continue;
            }

            UMeshComponent* MeshComponent =
                Cast<UMeshComponent>(ActorComponent);

            if (!MeshComponent)
            {
                continue;
            }

            FTABasePassComponentDetail Detail =
                BuildComponentDetail(
                    Actor,
                    MeshComponent,
                    Result.Warnings,
                    UniqueMeshPaths,
                    UniqueMaterialPaths
                );

            AllComponents.Add(MoveTemp(Detail));
        }
    }

    Result.ComponentsScanned = AllComponents.Num();


    // --------------------------------------------------
    // Summary (based on the FULL scan, never truncated)
    // --------------------------------------------------

    for (const FTABasePassComponentDetail& Detail :
         AllComponents)
    {
        ++Result.Summary.MeshComponentCount;

        // Category counts (mutually exclusive; sum equals
        // meshComponentCount).
        if (Detail.ComponentCategory == TEXT("LandscapeGrass"))
        {
            ++Result.Summary.LandscapeGrassComponentCount;
        }
        else if (Detail.ComponentCategory == TEXT("Foliage"))
        {
            ++Result.Summary.FoliageComponentCount;
        }
        else if (Detail.ComponentCategory ==
                 TEXT("PCGProceduralISM"))
        {
            ++Result.Summary.PcgProceduralIsmComponentCount;
        }
        else if (Detail.ComponentCategory == TEXT("HISM"))
        {
            ++Result.Summary.HismComponentCount;
        }
        else if (Detail.ComponentCategory == TEXT("ISM"))
        {
            ++Result.Summary.IsmComponentCount;
        }
        else if (Detail.ComponentCategory ==
                 TEXT("SkeletalMesh"))
        {
            ++Result.Summary.SkeletalMeshComponentCount;
        }
        else if (Detail.ComponentCategory ==
                 TEXT("StaticMesh"))
        {
            ++Result.Summary.StaticMeshComponentCount;
        }
        else
        {
            ++Result.Summary.OtherMeshComponentCount;
        }

        // Nanite tri-state. null (no Nanite semantics) is
        // unknown, NOT non-Nanite.
        if (Detail.NaniteConfigured.bHasValue)
        {
            if (Detail.NaniteConfigured.Value)
            {
                ++Result.Summary
                    .NaniteConfiguredComponentCount;
            }
            else
            {
                ++Result.Summary
                    .NonNaniteConfiguredComponentCount;
            }
        }
        else
        {
            ++Result.Summary.NaniteUnknownComponentCount;
        }

        // Visibility / registration facts.
        if (Detail.Visible)
        {
            ++Result.Summary.VisibleComponentCount;
        }
        else
        {
            ++Result.Summary.NotVisibleComponentCount;
        }

        if (Detail.Registered)
        {
            ++Result.Summary.RegisteredComponentCount;
        }
        else
        {
            ++Result.Summary.UnregisteredComponentCount;
        }

        // bRenderInMainPass tri-state.
        if (Detail.BasePassRelevance.RenderInMainPass.bHasValue)
        {
            if (Detail.BasePassRelevance
                    .RenderInMainPass.Value)
            {
                ++Result.Summary.RenderInMainPassTrueCount;
            }
            else
            {
                ++Result.Summary.RenderInMainPassFalseCount;
            }
        }
        else
        {
            ++Result.Summary.RenderInMainPassUnknownCount;
        }

        // bRenderInDepthPass tri-state.
        if (Detail.RenderInDepthPass.bHasValue)
        {
            if (Detail.RenderInDepthPass.Value)
            {
                ++Result.Summary.RenderInDepthPassTrueCount;
            }
            else
            {
                ++Result.Summary.RenderInDepthPassFalseCount;
            }
        }
        else
        {
            ++Result.Summary.RenderInDepthPassUnknownCount;
        }

        // BasePass configuration gate.
        if (Detail.BasePassRelevance
                .ConfiguredMainPassCandidate)
        {
            ++Result.Summary
                .ConfiguredMainPassCandidateCount;
        }

        if (Detail.CastShadow)
        {
            ++Result.Summary.ShadowCastingComponentCount;
        }

        if (Detail.MaterialFeatures
                .AnyOpaqueOrMaskedSurface)
        {
            ++Result.Summary
                .SurfaceOpaqueOrMaskedComponentCount;
        }

        if (Detail.MaterialFeatures.AnyOpaque)
        {
            ++Result.Summary.OpaqueComponentCount;
        }

        if (Detail.MaterialFeatures.AnyMasked)
        {
            ++Result.Summary.MaskedComponentCount;
        }

        if (Detail.MaterialFeatures.AnyTranslucent)
        {
            ++Result.Summary.TranslucentComponentCount;
        }

        if (Detail.MaterialFeatures.AnyTwoSided)
        {
            ++Result.Summary.TwoSidedComponentCount;
        }

        if (Detail.MaterialFeatures.AnyWPO)
        {
            ++Result.Summary.WpoComponentCount;
        }

        if (Detail.MaterialFeatures.AnyOpaque &&
            Detail.MaterialFeatures.AnyMasked)
        {
            ++Result.Summary
                .MixedOpaqueMaskedComponentCount;
        }

        if (Detail.MaterialFeatures
                .AnySingleLayerWater.bHasValue &&
            Detail.MaterialFeatures
                .AnySingleLayerWater.Value)
        {
            ++Result.Summary
                .SingleLayerWaterComponentCount;
        }

        // Instance totals. The three kinds are NEVER summed.
        if (Detail.LogicalInstanceCount.bHasValue)
        {
            Result.Summary.TotalLogicalInstances +=
                Detail.LogicalInstanceCount.Value;
        }

        if (Detail.RenderInstanceCount.bHasValue)
        {
            Result.Summary.TotalRenderInstances +=
                Detail.RenderInstanceCount.Value;
        }

        if (Detail.ProceduralInstanceCount.bHasValue)
        {
            Result.Summary.TotalProceduralInstances +=
                Detail.ProceduralInstanceCount.Value;
        }
    }

    Result.Summary.UniqueMeshCount =
        UniqueMeshPaths.Num();

    Result.Summary.UniqueMaterialCount =
        UniqueMaterialPaths.Num();


    // --------------------------------------------------
    // Candidate buckets (deterministic, capped)
    // --------------------------------------------------

    // topByInstanceCount: instanceRankingValue desc.
    {
        TArray<int32> Indices;

        Indices.Reserve(AllComponents.Num());

        for (int32 Index = 0;
             Index < AllComponents.Num();
             ++Index)
        {
            Indices.Add(Index);
        }

        Indices.Sort(
            [&AllComponents](
                int32 IndexA,
                int32 IndexB)
            {
                const FTABasePassComponentDetail& A =
                    AllComponents[IndexA];

                const FTABasePassComponentDetail& B =
                    AllComponents[IndexB];

                FString SourceA;
                FString SourceB;

                const int32 ValueA =
                    GetInstanceRankingValue(A, SourceA);

                const int32 ValueB =
                    GetInstanceRankingValue(B, SourceB);

                if (ValueA != ValueB)
                {
                    return ValueA > ValueB;
                }

                return ComponentNameLess(A, B);
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.TopByInstanceCount =
            IndicesToEntries(Indices, AllComponents);
    }

    // topByLOD0TriangleCount: LOD 0 triangle count desc;
    // components without a valid LOD 0 count are excluded
    // (null mesh excluded only from this bucket).
    {
        TArray<int32> Indices;

        Indices.Reserve(AllComponents.Num());

        for (int32 Index = 0;
             Index < AllComponents.Num();
             ++Index)
        {
            if (GetLOD0TriangleSortKey(
                    AllComponents[Index]) >= 0)
            {
                Indices.Add(Index);
            }
        }

        Indices.Sort(
            [&AllComponents](
                int32 IndexA,
                int32 IndexB)
            {
                const int64 KeyA =
                    GetLOD0TriangleSortKey(
                        AllComponents[IndexA]
                    );

                const int64 KeyB =
                    GetLOD0TriangleSortKey(
                        AllComponents[IndexB]
                    );

                if (KeyA != KeyB)
                {
                    return KeyA > KeyB;
                }

                return ComponentNameLess(
                    AllComponents[IndexA],
                    AllComponents[IndexB]
                );
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.TopByLOD0TriangleCount =
            IndicesToEntries(Indices, AllComponents);
    }

    // topByBoundsSize: bounds diagonal desc.
    {
        TArray<int32> Indices;

        Indices.Reserve(AllComponents.Num());

        for (int32 Index = 0;
             Index < AllComponents.Num();
             ++Index)
        {
            Indices.Add(Index);
        }

        Indices.Sort(
            [&AllComponents](
                int32 IndexA,
                int32 IndexB)
            {
                const float DiagonalA =
                    GetBoundsDiagonalMeters(
                        AllComponents[IndexA]
                    );

                const float DiagonalB =
                    GetBoundsDiagonalMeters(
                        AllComponents[IndexB]
                    );

                if (DiagonalA != DiagonalB)
                {
                    return DiagonalA > DiagonalB;
                }

                return ComponentNameLess(
                    AllComponents[IndexA],
                    AllComponents[IndexB]
                );
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.TopByBoundsSize =
            IndicesToEntries(Indices, AllComponents);
    }

    // topByMaterialSlotCount: material slot count desc.
    // Material-slot structural ordering only, NOT a shader
    // cost ranking.
    {
        TArray<int32> Indices;

        Indices.Reserve(AllComponents.Num());

        for (int32 Index = 0;
             Index < AllComponents.Num();
             ++Index)
        {
            Indices.Add(Index);
        }

        Indices.Sort(
            [&AllComponents](
                int32 IndexA,
                int32 IndexB)
            {
                const int32 SlotsA =
                    AllComponents[IndexA]
                        .MaterialFeatures.MaterialSlotCount;

                const int32 SlotsB =
                    AllComponents[IndexB]
                        .MaterialFeatures.MaterialSlotCount;

                if (SlotsA != SlotsB)
                {
                    return SlotsA > SlotsB;
                }

                return ComponentNameLess(
                    AllComponents[IndexA],
                    AllComponents[IndexB]
                );
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.TopByMaterialSlotCount =
            IndicesToEntries(Indices, AllComponents);
    }

    // Filter buckets: alpha order, capped.
    auto BuildFilterBucket =
        [&](
            const TFunctionRef<
                bool(const FTABasePassComponentDetail&)>&
                Predicate,
            TArray<FTABasePassBucketEntry>& OutBucket)
        {
            TArray<int32> Indices;

            Indices.Reserve(AllComponents.Num());

            for (int32 Index = 0;
                 Index < AllComponents.Num();
                 ++Index)
            {
                if (Predicate(AllComponents[Index]))
                {
                    Indices.Add(Index);
                }
            }

            Indices.Sort(
                [&AllComponents](
                    int32 IndexA,
                    int32 IndexB)
                {
                    return ComponentNameLess(
                        AllComponents[IndexA],
                        AllComponents[IndexB]
                    );
                }
            );

            CapBucket(
                Indices,
                Result.CandidateBucketsTruncated
            );

            OutBucket =
                IndicesToEntries(Indices, AllComponents);
        };

    BuildFilterBucket(
        [](const FTABasePassComponentDetail& C)
        {
            return C.BasePassRelevance
                .ConfiguredMainPassCandidate;
        },
        Result.CandidateBuckets.ConfiguredMainPassCandidates
    );

    BuildFilterBucket(
        [](const FTABasePassComponentDetail& C)
        {
            return C.MaterialFeatures.AnyMasked;
        },
        Result.CandidateBuckets.MaskedComponents
    );

    BuildFilterBucket(
        [](const FTABasePassComponentDetail& C)
        {
            return C.MaterialFeatures.AnyTwoSided;
        },
        Result.CandidateBuckets.TwoSidedComponents
    );

    BuildFilterBucket(
        [](const FTABasePassComponentDetail& C)
        {
            return C.MaterialFeatures.AnyWPO;
        },
        Result.CandidateBuckets.WpoComponents
    );

    // anyMasked && anyTwoSided && anyWPO. Configuration
    // population sample only (no overdraw / cost implication).
    BuildFilterBucket(
        [](const FTABasePassComponentDetail& C)
        {
            return C.MaterialFeatures.AnyMasked &&
                C.MaterialFeatures.AnyTwoSided &&
                C.MaterialFeatures.AnyWPO;
        },
        Result.CandidateBuckets.MaskedTwoSidedWpoComponents
    );

    BuildFilterBucket(
        [](const FTABasePassComponentDetail& C)
        {
            return C.MaterialFeatures.AnyTranslucent;
        },
        Result.CandidateBuckets.TranslucentComponents
    );

    BuildFilterBucket(
        [](const FTABasePassComponentDetail& C)
        {
            return C.MaterialFeatures.AnyOpaque;
        },
        Result.CandidateBuckets.OpaqueComponents
    );

    BuildFilterBucket(
        [](const FTABasePassComponentDetail& C)
        {
            return C.MaterialFeatures.AnyOpaque &&
                C.MaterialFeatures.AnyMasked;
        },
        Result.CandidateBuckets.MixedOpaqueMaskedComponents
    );

    // Nanite: only CONFIRMED configured / non-configured.
    // null (no Nanite semantics) is excluded from both.
    BuildFilterBucket(
        [](const FTABasePassComponentDetail& C)
        {
            return C.NaniteConfigured.bHasValue &&
                C.NaniteConfigured.Value;
        },
        Result.CandidateBuckets.NaniteComponents
    );

    BuildFilterBucket(
        [](const FTABasePassComponentDetail& C)
        {
            return C.NaniteConfigured.bHasValue &&
                !C.NaniteConfigured.Value;
        },
        Result.CandidateBuckets.NonNaniteComponents
    );

    // Only CONFIRMED false; null (unknown) is excluded.
    BuildFilterBucket(
        [](const FTABasePassComponentDetail& C)
        {
            return C.BasePassRelevance
                       .RenderInMainPass.bHasValue &&
                !C.BasePassRelevance
                     .RenderInMainPass.Value;
        },
        Result.CandidateBuckets.RenderInMainPassFalseComponents
    );

    BuildFilterBucket(
        [](const FTABasePassComponentDetail& C)
        {
            return C.MaterialFeatures
                       .AnySingleLayerWater.bHasValue &&
                C.MaterialFeatures
                    .AnySingleLayerWater.Value;
        },
        Result.CandidateBuckets.SingleLayerWaterComponents
    );


    // --------------------------------------------------
    // Details (sorted, capped) + truncation flags
    // --------------------------------------------------

    TArray<FTABasePassComponentDetail> SortedDetails =
        AllComponents;

    SortedDetails.Sort(
        [](const FTABasePassComponentDetail& A,
           const FTABasePassComponentDetail& B)
        {
            return ComponentNameLess(A, B);
        }
    );

    Result.ComponentDetailsTruncated =
        SortedDetails.Num() > MaxBasePassDetailsHardLimit;

    if (Result.ComponentDetailsTruncated)
    {
        SortedDetails.SetNum(MaxBasePassDetailsHardLimit);
    }

    Result.Details =
        MoveTemp(SortedDetails);


    // --------------------------------------------------
    // Success
    // --------------------------------------------------

    Result.bSuccess = true;

    Result.Message =
        FString::Printf(
            TEXT(
                "BasePass render summary collected: "
                "%d mesh component(s), "
                "%d configured main-pass candidate(s), "
                "%d Nanite-configured / %d non-Nanite / "
                "%d Nanite-unknown, "
                "%d visible / %d not visible."
            ),
            Result.Summary.MeshComponentCount,
            Result.Summary.ConfiguredMainPassCandidateCount,
            Result.Summary.NaniteConfiguredComponentCount,
            Result.Summary.NonNaniteConfiguredComponentCount,
            Result.Summary.NaniteUnknownComponentCount,
            Result.Summary.VisibleComponentCount,
            Result.Summary.NotVisibleComponentCount
        );

    return Result;
}


// --------------------------------------------------------------
// GetTranslucencyRenderSummary()
//
// Loaded-scene translucency configuration facts only. No
// RenderDoc facts, no current-frame Translucency draw lists, no
// GPU timing, no overdraw / refraction / bottleneck verdicts.
// --------------------------------------------------------------

namespace TATranslucencyPrivate
{
    // Per-bucket entry cap (Top 20).
    static constexpr int32 MaxTranslucencyBucketEntries = 20;

    // Hard limit for component-detail representation (32).
    static constexpr int32 MaxTranslucencyDetailsHardLimit = 32;


    // Local nullable helpers (same pattern as the other
    // namespaces; shadow and foliage are not touched).
    static FTANullableBoolean MakeNullableBoolean(bool bValue)
    {
        FTANullableBoolean Result;
        Result.bHasValue = true;
        Result.Value = bValue;
        return Result;
    }


    static FTANullableInt32 MakeNullableInt32(int32 Value)
    {
        FTANullableInt32 Result;
        Result.bHasValue = true;
        Result.Value = Value;
        return Result;
    }


    static void AddWarning(
        TArray<FString>& Warnings,
        const TCHAR* Code,
        const FString& Detail)
    {
        Warnings.Add(
            FString::Printf(
                TEXT("%s: %s"),
                Code,
                *Detail
            )
        );
    }


    // --------------------------------------------------
    // Component category (most-derived, mutually exclusive,
    // class checks only — never name-string heuristics)
    // --------------------------------------------------

    // "LandscapeGrass" | "Foliage" | "PCGProceduralISM" |
    // "HISM" | "ISM" | "SkeletalMesh" | "StaticMesh" |
    // "Niagara" | "OtherPrimitive"
    static FString GetComponentCategory(
        const UPrimitiveComponent* Component)
    {
        if (!Component || !Component->GetClass())
        {
            return TEXT("OtherPrimitive");
        }

        // Reuses the verified foliage class lookup. Verified UE
        // 5.8.1: UNiagaraComponent overrides GetUsedMaterials
        // (NiagaraComponent.h), so Niagara materials are
        // enumerable without touching Niagara headers.
        if (const UClass* NiagaraClass =
                TASceneFoliagePrivate::FindFoliageClass(
                    TEXT("/Script/Niagara.NiagaraComponent")
                ))
        {
            if (Component->IsA(NiagaraClass))
            {
                return TEXT("Niagara");
            }
        }

        // Mesh family: reuse the verified BasePass most-derived
        // classification. Its "OtherMesh" fallback becomes
        // "OtherPrimitive" here.
        if (const UMeshComponent* MeshComponent =
                Cast<UMeshComponent>(Component))
        {
            const FString Category =
                TABasePassPrivate::GetComponentCategory(
                    MeshComponent
                );

            if (Category != TEXT("OtherMesh"))
            {
                return Category;
            }
        }

        return TEXT("OtherPrimitive");
    }


    // --------------------------------------------------
    // Material enumeration
    // --------------------------------------------------

    // An empty result only means "no verifiable material facts
    // were enumerated this scan" — it does NOT mean the
    // component type is unsupported. Reflection is not used to
    // classify component support.
    static void EnumerateMaterials(
        const UPrimitiveComponent* Component,
        TArray<const UMaterialInterface*>& OutMaterials)
    {
        OutMaterials.Reset();

        if (const UMeshComponent* MeshComponent =
                Cast<UMeshComponent>(Component))
        {
            // Same slot口径 as the BasePass / material tools.
            const int32 Count =
                MeshComponent->GetNumMaterials();

            OutMaterials.Reserve(Count);

            for (int32 Index = 0; Index < Count; ++Index)
            {
                OutMaterials.Add(
                    MeshComponent->GetMaterial(Index)
                );
            }

            return;
        }

        // Niagara and other primitives: GetUsedMaterials.
        TArray<UMaterialInterface*> UsedMaterials;
        Component->GetUsedMaterials(UsedMaterials);

        OutMaterials.Reserve(UsedMaterials.Num());

        for (UMaterialInterface* Material : UsedMaterials)
        {
            OutMaterials.Add(Material);
        }
    }


    // --------------------------------------------------
    // Material facts (per slot; no texture queries)
    // --------------------------------------------------

    static void BuildMaterials(
        const UPrimitiveComponent* Component,
        const TArray<const UMaterialInterface*>& Materials,
        FTATranslucencyComponentDetail& Detail,
        TArray<FString>& Warnings,
        TSet<FString>& UniqueMaterialPaths)
    {
        Detail.MaterialSlotCount = Materials.Num();
        Detail.MaterialFeatures.MaterialSlotCount =
            Materials.Num();

        TSet<FString> TranslucentBlendModes;
        TSet<FString> TranslucencyPasses;

        int32 SlotIndex = 0;

        for (const UMaterialInterface* Material : Materials)
        {
            if (!IsValid(Material))
            {
                // Defensive: enumerated indices should resolve.
                AddWarning(
                    Warnings,
                    TEXT("TRANSLUCENCY_MATERIAL_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: material slot %d of %d "
                            "resolved to null"
                        ),
                        *Component->GetName(),
                        SlotIndex,
                        Materials.Num()
                    )
                );

                ++SlotIndex;
                continue;
            }

            // Unique identity: stable asset path, never the
            // display name.
            UniqueMaterialPaths.Add(Material->GetPathName());

            // Shared口径 with the material / foliage / BasePass
            // tools: Masked = BlendMode == BLEND_Masked exactly.
            const TAMaterialPrivate::FTAMaterialFeatureFlags
                Flags =
                    TAMaterialPrivate::GetMaterialFeatureFlags(
                        Material
                    );

            const EBlendMode BlendMode =
                Material->GetBlendMode();

            FString Domain;
            EMaterialDomain DomainValue = MD_MAX;

            const bool bHasDomain =
                TABasePassPrivate::ResolveMaterialDomain(
                    Material,
                    Domain,
                    DomainValue
                );

            // Value-based check (never a localized-string
            // comparison).
            const bool bSurface =
                bHasDomain &&
                (DomainValue == MD_Surface);

            // Translucent family per UE's own helper — not just
            // BLEND_Translucent.
            const bool bTranslucentFamily =
                IsTranslucentBlendMode(BlendMode);

            FTATranslucencyMaterialInfo Info;

            Info.SlotIndex = SlotIndex;

            Info.MaterialName =
                Material->GetName();

            Info.MaterialDomain = Domain;

            Info.IsSurface = bSurface;

            Info.BlendMode =
                TAMaterialPrivate::GetBlendModeString(
                    BlendMode
                );

            Info.IsTranslucentBlendMode =
                bTranslucentFamily;

            Info.TwoSided = Flags.TwoSided;

            Info.UsesWorldPositionOffset =
                Flags.UsesWorldPositionOffset;

            Info.HasSingleLayerWaterShadingModel =
                MakeNullableBoolean(
                    Material
                        ->GetShadingModels()
                        .HasShadingModel(
                            MSM_SingleLayerWater
                        )
                );

            // Verified UE 5.8.1 public API: UMaterial::
            // TranslucencyPass (TEnumAsByte<EMaterialTranslucencyPass>)
            // and bDisableDepthTest. Raw enum name, same style as
            // MaterialDomainString.
            const UMaterial* BaseMaterial =
                Material->GetMaterial();

            if (IsValid(BaseMaterial))
            {
                const EMaterialTranslucencyPass Pass =
                    BaseMaterial
                        ->TranslucencyPass
                        .GetValue();

                const UEnum* PassEnum =
                    StaticEnum<EMaterialTranslucencyPass>();

                Info.TranslucencyPass = PassEnum
                    ? PassEnum->GetNameStringByValue(
                          int64(Pass)
                      )
                    : TEXT("");

                Info.DisableDepthTest =
                    MakeNullableBoolean(
                        BaseMaterial->bDisableDepthTest != 0
                    );
            }

            if (bSurface)
            {
                ++Detail.MaterialFeatures
                    .SurfaceMaterialCount;
            }

            const bool bSurfaceTranslucent =
                bSurface && bTranslucentFamily;

            if (bSurfaceTranslucent)
            {
                ++Detail.MaterialFeatures
                    .SurfaceTranslucentMaterialCount;

                Detail.MaterialFeatures
                    .AnySurfaceTranslucent = true;

                Detail.TranslucencyRelevance
                    .HasSurfaceTranslucentMaterial = true;

                TranslucentBlendModes.Add(
                    Info.BlendMode
                );

                if (!Info.TranslucencyPass.IsEmpty())
                {
                    TranslucencyPasses.Add(
                        Info.TranslucencyPass
                    );
                }

                // TwoSided / WPO of the TRANSLUCENT SLOT itself
                // (never an opaque slot of the same component).
                if (Flags.TwoSided)
                {
                    Detail.MaterialFeatures
                        .AnyTwoSidedTranslucent = true;
                }

                if (Flags.UsesWorldPositionOffset)
                {
                    Detail.MaterialFeatures
                        .AnyWPOTranslucent = true;
                }

                if (Info.DisableDepthTest.bHasValue)
                {
                    if (!Detail.MaterialFeatures
                             .AnyDisableDepthTestTranslucent
                             .bHasValue)
                    {
                        Detail.MaterialFeatures
                            .AnyDisableDepthTestTranslucent =
                                MakeNullableBoolean(false);
                    }

                    if (Info.DisableDepthTest.Value)
                    {
                        Detail.MaterialFeatures
                            .AnyDisableDepthTestTranslucent
                            .Value = true;
                    }
                }

                // Exact blend-mode-enum flags (enum comparison
                // only, never material names).
                if (BlendMode == BLEND_Additive)
                {
                    Detail.MaterialFeatures
                        .AnyAdditive = true;
                }
                else if (BlendMode == BLEND_Modulate)
                {
                    Detail.MaterialFeatures
                        .AnyModulate = true;
                }
                else if (BlendMode == BLEND_AlphaComposite)
                {
                    Detail.MaterialFeatures
                        .AnyAlphaComposite = true;
                }
                else if (BlendMode == BLEND_AlphaHoldout)
                {
                    Detail.MaterialFeatures
                        .AnyAlphaHoldout = true;
                }
            }

            if (bSurface &&
                (BlendMode == BLEND_Opaque ||
                 BlendMode == BLEND_Masked))
            {
                ++Detail.MaterialFeatures
                    .SurfaceOpaqueOrMaskedMaterialCount;

                Detail.MaterialFeatures
                    .AnyOpaqueOrMaskedSurface = true;

                Detail.TranslucencyRelevance
                    .HasSurfaceOpaqueOrMaskedMaterial = true;
            }

            if (Info.HasSingleLayerWaterShadingModel.bHasValue)
            {
                if (!Detail.MaterialFeatures
                         .AnySingleLayerWater.bHasValue)
                {
                    Detail.MaterialFeatures
                        .AnySingleLayerWater =
                            MakeNullableBoolean(false);
                }

                if (Info.HasSingleLayerWaterShadingModel.Value)
                {
                    Detail.MaterialFeatures
                        .AnySingleLayerWater.Value = true;
                }
            }

            Detail.Materials.Add(MoveTemp(Info));
            ++SlotIndex;
        }

        // Deterministic ordering (TSet iteration order is not).
        TArray<FString> SortedBlendModes =
            TranslucentBlendModes.Array();
        SortedBlendModes.Sort();

        TArray<FString> SortedPasses =
            TranslucencyPasses.Array();
        SortedPasses.Sort();

        Detail.MaterialFeatures.TranslucentBlendModes =
            MoveTemp(SortedBlendModes);

        Detail.MaterialFeatures.TranslucencyPasses =
            MoveTemp(SortedPasses);
    }


    // --------------------------------------------------
    // Component detail builder
    // --------------------------------------------------

    static FTATranslucencyComponentDetail BuildComponentDetail(
        const AActor* Actor,
        const UPrimitiveComponent* Component,
        TArray<FString>& Warnings,
        TSet<FString>& UniqueMeshPaths,
        TSet<FString>& UniqueMaterialPaths,
        TMap<FString, int32>& NiagaraUnverifiedCounts)
    {
        FTATranslucencyComponentDetail Detail;

        Detail.ActorLabel = Actor->GetActorLabel();

        Detail.ActorClass = Actor->GetClass()
            ? Actor->GetClass()->GetPathName()
            : TEXT("");

        Detail.ComponentName = Component->GetName();

        Detail.ComponentClass = Component->GetClass()
            ? Component->GetClass()->GetPathName()
            : TEXT("");

        Detail.ComponentCategory =
            GetComponentCategory(Component);

        Detail.Mobility =
            TASelectedActorPrivate::MobilityToString(
                Component->Mobility
            );

        Detail.Registered = Component->IsRegistered();

        Detail.Visible = Component->IsVisible();

        Detail.HiddenInGame =
            MakeNullableBoolean(
                Component->bHiddenInGame
            );

        Detail.RenderInMainPass =
            MakeNullableBoolean(
                Component->bRenderInMainPass
            );

        Detail.RenderInDepthPass =
            MakeNullableBoolean(
                Component->bRenderInDepthPass
            );

        Detail.CastShadow = Component->CastShadow;

        // Verified UE 5.8.1 public field
        // (PrimitiveComponent.h). Ordering configuration fact,
        // NOT a GPU-cost score.
        Detail.TranslucencySortPriority =
            MakeNullableInt32(
                Component->TranslucencySortPriority
            );

        // ------------------------------------------------
        // Mesh asset (per mesh family)
        // ------------------------------------------------

        UStaticMesh* StaticMesh = nullptr;
        USkeletalMesh* SkeletalMesh = nullptr;

        if (const USkeletalMeshComponent* SkelComponent =
                Cast<USkeletalMeshComponent>(Component))
        {
            SkeletalMesh =
                SkelComponent->GetSkeletalMeshAsset();

            if (!IsValid(SkeletalMesh))
            {
                AddWarning(
                    Warnings,
                    TEXT("TRANSLUCENCY_MESH_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: skeletal mesh asset "
                            "resolved to null"
                        ),
                        *Component->GetName()
                    )
                );
            }
        }
        else if (const UStaticMeshComponent* SMC =
                     Cast<UStaticMeshComponent>(Component))
        {
            StaticMesh = SMC->GetStaticMesh();

            if (!IsValid(StaticMesh))
            {
                AddWarning(
                    Warnings,
                    TEXT("TRANSLUCENCY_MESH_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: static mesh resolved to null"
                        ),
                        *Component->GetName()
                    )
                );
            }
        }
        // Generic primitives: no mesh query; MeshName stays "".

        if (IsValid(StaticMesh))
        {
            Detail.MeshName = StaticMesh->GetName();
            Detail.MeshPath = StaticMesh->GetPathName();
            UniqueMeshPaths.Add(StaticMesh->GetPathName());
        }
        else if (IsValid(SkeletalMesh))
        {
            Detail.MeshName = SkeletalMesh->GetName();
            Detail.MeshPath = SkeletalMesh->GetPathName();
            UniqueMeshPaths.Add(SkeletalMesh->GetPathName());
        }

        // ------------------------------------------------
        // Nanite tri-state (asset configuration only).
        // Only StaticMesh assets carry Nanite semantics;
        // null = unknown, NOT "non-Nanite".
        // ------------------------------------------------

        if (IsValid(StaticMesh))
        {
            Detail.NaniteConfigured =
                MakeNullableBoolean(
                    StaticMesh->IsNaniteEnabled()
                );

            Detail.HasValidNaniteData =
                MakeNullableBoolean(
                    StaticMesh->HasValidNaniteData()
                );
        }

        // ------------------------------------------------
        // LOD facts. currentFrameLod is always null:
        // current-frame selected LOD is NOT measured.
        // ------------------------------------------------

        if (IsValid(StaticMesh))
        {
            const FStaticMeshRenderData* RenderData =
                StaticMesh->GetRenderData();

            if (!RenderData)
            {
                AddWarning(
                    Warnings,
                    TEXT("TRANSLUCENCY_LOD_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: mesh %s has no render data; "
                            "lod0TriangleCount stays null"
                        ),
                        *Component->GetName(),
                        *StaticMesh->GetName()
                    )
                );
            }
            else
            {
                Detail.Lod.Lod0TriangleCount =
                    MakeNullableInt32(
                        StaticMesh->GetNumTriangles(0)
                    );
            }

            Detail.Lod.LodCount =
                MakeNullableInt32(
                    StaticMesh->GetNumLODs()
                );

            // Verified UE 5.8.1: ForcedLodModel and MinLOD are
            // public fields on UStaticMeshComponent.
            if (const UStaticMeshComponent* SMC =
                    Cast<UStaticMeshComponent>(Component))
            {
                Detail.Lod.ForcedLod =
                    MakeNullableInt32(
                        SMC->ForcedLodModel
                    );

                Detail.Lod.MinLod =
                    MakeNullableInt32(
                        SMC->MinLOD
                    );
            }
        }

        // ------------------------------------------------
        // Bounds (UE units = cm, converted here)
        // ------------------------------------------------

        const FBoxSphereBounds Bounds =
            Component->GetBounds();

        Detail.BoundsSizeMeters =
            TASelectedActorPrivate::UUToMeters(
                Bounds.BoxExtent * 2.0
            );

        // ------------------------------------------------
        // Instance counts. The three kinds are NEVER summed.
        // ------------------------------------------------

        if (Detail.ComponentCategory ==
            TEXT("PCGProceduralISM"))
        {
            const UStaticMeshComponent* SMC =
                CastChecked<UStaticMeshComponent>(Component);

            if (SMC->FindFunction(
                    TEXT("GetNumInstances")) == nullptr)
            {
                AddWarning(
                    Warnings,
                    TEXT("TRANSLUCENCY_INSTANCE_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: PCG GetNumInstances function "
                            "not found; proceduralInstanceCount "
                            "stays null"
                        ),
                        *Component->GetName()
                    )
                );
            }
            else
            {
                Detail.ProceduralInstanceCount =
                    MakeNullableInt32(
                        TASelectedActorPrivate::
                            GetPCGProceduralInstanceCount(
                                const_cast<UStaticMeshComponent*>(
                                    SMC
                                )
                            )
                    );
            }
        }
        else if (const UInstancedStaticMeshComponent* ISM =
                     Cast<UInstancedStaticMeshComponent>(
                         Component))
        {
            Detail.LogicalInstanceCount =
                MakeNullableInt32(
                    ISM->GetInstanceCount()
                );

            Detail.RenderInstanceCount =
                MakeNullableInt32(
                    ISM->GetNumRenderInstances()
                );
        }

        // ------------------------------------------------
        // Materials + translucency relevance
        // ------------------------------------------------

        TArray<const UMaterialInterface*> Materials;

        EnumerateMaterials(
            Component,
            Materials
        );

        // Niagara is the one special case: it may carry
        // renderer-level materials, but when GetUsedMaterials
        // returns empty at runtime those materials cannot be
        // verified. Recorded once per class to keep the warning
        // list bounded. No blend mode / translucent status is
        // ever guessed.
        if (Materials.Num() == 0 &&
            Detail.ComponentCategory == TEXT("Niagara"))
        {
            const FString ClassPath =
                Component->GetClass()
                    ? Component->GetClass()->GetPathName()
                    : TEXT("");

            NiagaraUnverifiedCounts.FindOrAdd(
                ClassPath
            ) += 1;
        }

        BuildMaterials(
            Component,
            Materials,
            Detail,
            Warnings,
            UniqueMaterialPaths
        );

        Detail.TranslucencyRelevance.IsTranslucentOnly =
            Detail.MaterialFeatures.AnySurfaceTranslucent &&
            !Detail.MaterialFeatures.AnyOpaqueOrMaskedSurface;

        Detail.TranslucencyRelevance.IsMixedSurface =
            Detail.MaterialFeatures.AnySurfaceTranslucent &&
            Detail.MaterialFeatures.AnyOpaqueOrMaskedSurface;

        // Gate: registered && visible && at least one Surface
        // translucent material slot. renderInMainPass is NOT
        // part of the gate (kept as a separate configuration
        // fact). Unknown / unavailable never passes the gate.
        const bool bGatePassed =
            Detail.Registered &&
            Detail.Visible &&
            Detail.MaterialFeatures.AnySurfaceTranslucent;

        Detail.TranslucencyRelevance
            .ConfiguredTranslucencyCandidate =
                MakeNullableBoolean(bGatePassed);

        if (!Detail.Registered)
        {
            Detail.TranslucencyRelevance.Basis.Add(
                TEXT("not registered")
            );
        }

        if (!Detail.Visible)
        {
            Detail.TranslucencyRelevance.Basis.Add(
                TEXT("not visible")
            );
        }

        if (!Detail.MaterialFeatures.AnySurfaceTranslucent)
        {
            Detail.TranslucencyRelevance.Basis.Add(
                TEXT("no Surface translucent material")
            );
        }

        if (bGatePassed)
        {
            Detail.TranslucencyRelevance.Basis.Add(
                TEXT(
                    "passes loaded-scene translucency "
                    "configuration gate"
                )
            );
        }

        return Detail;
    }


    // --------------------------------------------------
    // Bucket helpers (deterministic, no composite score)
    // --------------------------------------------------

    // Display-ordering value only, NOT a performance ranking.
    // Precedence: procedural -> render -> logical.
    // First non-null value (not first non-zero).
    static int32 GetInstanceRankingValue(
        const FTATranslucencyComponentDetail& Component,
        FString& OutSource)
    {
        if (Component.ProceduralInstanceCount.bHasValue)
        {
            OutSource = TEXT("procedural");
            return Component.ProceduralInstanceCount.Value;
        }

        if (Component.RenderInstanceCount.bHasValue)
        {
            OutSource = TEXT("render");
            return Component.RenderInstanceCount.Value;
        }

        if (Component.LogicalInstanceCount.bHasValue)
        {
            OutSource = TEXT("logical");
            return Component.LogicalInstanceCount.Value;
        }

        OutSource = TEXT("none");
        return 0;
    }


    // Fully deterministic tiebreak for equal sort keys.
    static bool ComponentNameLess(
        const FTATranslucencyComponentDetail& A,
        const FTATranslucencyComponentDetail& B)
    {
        if (A.ActorLabel != B.ActorLabel)
        {
            return A.ActorLabel < B.ActorLabel;
        }

        if (A.ComponentName != B.ComponentName)
        {
            return A.ComponentName < B.ComponentName;
        }

        return A.ActorClass < B.ActorClass;
    }


    static FTATranslucencyBucketEntry BuildBucketEntry(
        const FTATranslucencyComponentDetail& Detail)
    {
        FTATranslucencyBucketEntry Entry;

        Entry.ActorLabel = Detail.ActorLabel;

        Entry.ComponentName = Detail.ComponentName;

        Entry.ComponentCategory = Detail.ComponentCategory;

        Entry.MeshName = Detail.MeshName;

        Entry.Visible = Detail.Visible;

        Entry.Registered = Detail.Registered;

        Entry.CastShadow = Detail.CastShadow;

        Entry.TranslucencySortPriority =
            Detail.TranslucencySortPriority;

        Entry.InstanceRankingValue =
            GetInstanceRankingValue(
                Detail,
                Entry.InstanceRankingSource
            );

        Entry.BoundsSizeMeters =
            Detail.BoundsSizeMeters;

        Entry.NaniteConfigured =
            Detail.NaniteConfigured;

        Entry.Lod0TriangleCount =
            Detail.Lod.Lod0TriangleCount;

        Entry.MaterialSlotCount =
            Detail.MaterialSlotCount;

        Entry.MaterialFeatures =
            Detail.MaterialFeatures;

        Entry.ConfiguredTranslucencyCandidate =
            Detail.TranslucencyRelevance
                .ConfiguredTranslucencyCandidate;

        return Entry;
    }


    static TArray<FTATranslucencyBucketEntry>
    IndicesToEntries(
        const TArray<int32>& Indices,
        const TArray<FTATranslucencyComponentDetail>& All)
    {
        TArray<FTATranslucencyBucketEntry> Entries;

        Entries.Reserve(Indices.Num());

        for (int32 Index : Indices)
        {
            Entries.Add(
                BuildBucketEntry(All[Index])
            );
        }

        return Entries;
    }


    static void CapBucket(
        TArray<int32>& Indices,
        bool& bOutTruncated)
    {
        if (Indices.Num() >
            MaxTranslucencyBucketEntries)
        {
            Indices.SetNum(
                MaxTranslucencyBucketEntries
            );
            bOutTruncated = true;
        }
    }
}


FTATranslucencyRenderResult
UTASceneRenderToolset::GetTranslucencyRenderSummary()
{
    using namespace TATranslucencyPrivate;

    FTATranslucencyRenderResult Result;


    // --------------------------------------------------
    // Editor / World
    // --------------------------------------------------

    if (!GEditor)
    {
        Result.Message = TEXT("GEditor is unavailable.");
        return Result;
    }

    UWorld* World = GEditor->GetEditorWorldContext(false).World();

    if (!World)
    {
        Result.Message = TEXT("Editor World is unavailable.");
        return Result;
    }


    // --------------------------------------------------
    // Context
    // --------------------------------------------------

    Result.SchemaVersion = 2;

    if (World->GetPackage())
    {
        Result.Context.LevelPackage =
            World->GetPackage()->GetName();
    }

    Result.Context.WorldName = World->GetName();

    Result.Context.NaniteEnabled =
        TASceneRenderSummaryPrivate::GetCVarInt(
            TEXT("r.Nanite")
        ) > 0;

    Result.Context.VirtualShadowMapsEnabled =
        TASceneRenderSummaryPrivate::GetCVarInt(
            TEXT("r.Shadow.Virtual.Enable")
        ) > 0;

    {
        FString FeatureLevelName;

        GetFeatureLevelName(
            GMaxRHIFeatureLevel,
            FeatureLevelName
        );

        Result.Context.FeatureLevel =
            FeatureLevelName;
    }

    Result.Context.ShaderPlatform =
        GEditor
            ->GetActiveShaderPlatformFriendlyName()
            .ToString();


    // --------------------------------------------------
    // Semantics (fixed text)
    // --------------------------------------------------

    Result.Semantics.TranslucencyCandidate =
        TEXT(
            "configuredTranslucencyCandidate is a loaded-scene "
            "configuration candidate. It does not prove "
            "current-frame Translucency draw submission."
        );

    Result.Semantics.CurrentFrameVisibility =
        TEXT(
            "Loaded-scene visibility/configuration does not "
            "prove current-frame camera visibility."
        );

    Result.Semantics.Material =
        TEXT(
            "Surface translucent material configuration is "
            "translucency-relevant but does not prove "
            "current-frame draw submission."
        );

    Result.Semantics.BlendMode =
        TEXT(
            "Blend mode is a material configuration fact. It "
            "does not by itself prove GPU cost, overdraw, "
            "refraction cost or pass timing."
        );

    Result.Semantics.TwoSided =
        TEXT(
            "Two-Sided translucent configuration does not by "
            "itself prove doubled cost."
        );

    Result.Semantics.Wpo =
        TEXT(
            "WPO on translucent material does not by itself "
            "prove Velocity cost or high vertex cost."
        );

    Result.Semantics.SortPriority =
        TEXT(
            "TranslucencySortPriority is an ordering "
            "configuration fact, not a GPU-cost score."
        );

    Result.Semantics.Lod =
        TEXT(
            "LOD configuration is not current-frame selected "
            "LOD."
        );

    Result.Semantics.Lod0Triangles =
        TEXT(
            "LOD0 triangle count is asset-level and not "
            "current-frame submitted/rasterized/shaded "
            "triangles."
        );

    Result.Semantics.InstanceCount =
        TEXT(
            "Logical, render and procedural instance counts "
            "use different semantics and must not be summed."
        );

    Result.Semantics.Bounds =
        TEXT(
            "Large bounds do not prove poor culling."
        );

    Result.Semantics.Nanite =
        TEXT(
            "Nanite configuration is an asset fact. Do not "
            "infer ordinary translucent-pass participation "
            "from NaniteConfigured alone."
        );

    Result.Semantics.SingleLayerWater =
        TEXT(
            "SingleLayerWater shading model is separate from "
            "ordinary translucency classification; translucency "
            "classification still follows material domain and "
            "blend mode."
        );

    Result.Semantics.Bucket =
        TEXT(
            "Candidate buckets are representative investigation "
            "ordering, not GPU-cost ranking or current-frame "
            "contributor lists."
        );

    Result.Semantics.PrimitiveScanScope =
        TEXT(
            "The scan covers loaded-scene UPrimitiveComponent "
            "instances, including non-renderable helper "
            "primitives (Box, Capsule, collision, billboard, "
            "arrow, ...). The all-UPrimitiveComponent scan "
            "population is not a renderable population."
        );

    Result.Semantics.MaterialBearingPopulation =
        TEXT(
            "materialBearingPrimitiveCount describes loaded-scene "
            "primitive components for which material facts were "
            "enumerated. It does not prove current-frame "
            "rendering or Translucency participation."
        );

    Result.Semantics.BlendModeBreakdown =
        TEXT(
            "blendModeBreakdown is a raw material-slot "
            "configuration breakdown across all resolved "
            "material domains. It must not be interpreted as a "
            "Surface Translucency population."
        );

    Result.Semantics.SurfaceTranslucentBlendModeBreakdown =
        TEXT(
            "surfaceTranslucentBlendModeBreakdown counts only "
            "Surface-domain translucent-family material slots "
            "(MD_Surface + IsTranslucentBlendMode). It is the "
            "Surface Translucency blend-mode population."
        );

    Result.Semantics.TranslucencyPassBreakdown =
        TEXT(
            "translucencyPassBreakdown counts only "
            "surface-translucent material slots (MD_Surface + "
            "IsTranslucentBlendMode). Opaque, Masked, Decal, "
            "PostProcess and other domains never enter it."
        );

    Result.Semantics.Coverage =
        TEXT(
            "coverage describes the scan/material-enumeration "
            "scope: all UPrimitiveComponent scan != renderable "
            "population != material-bearing population != "
            "configured translucency candidate population != "
            "current-frame Translucency participants."
        );


    // --------------------------------------------------
    // Scene traversal (single pass over all renderable
    // primitives)
    // --------------------------------------------------

    TArray<FTATranslucencyComponentDetail> AllComponents;

    // Unique identities over the FULL scan (stable asset paths,
    // never display names; null meshes / unresolvable materials
    // never enter the sets).
    TSet<FString> UniqueMeshPaths;
    TSet<FString> UniqueMaterialPaths;

    // Niagara classes whose GetUsedMaterials returned empty at
    // runtime (per-class, bounded coverage warnings).
    TMap<FString, int32> NiagaraUnverifiedCounts;

    for (TActorIterator<AActor> It(World); It; ++It)
    {
        AActor* Actor = *It;

        if (!IsValid(Actor) || Actor->IsTemplate())
        {
            continue;
        }

        TInlineComponentArray<UActorComponent*> Components;
        Actor->GetComponents(Components);

        for (UActorComponent* ActorComponent : Components)
        {
            if (!IsValid(ActorComponent))
            {
                continue;
            }

            UPrimitiveComponent* Primitive =
                Cast<UPrimitiveComponent>(ActorComponent);

            if (!Primitive)
            {
                continue;
            }

            FTATranslucencyComponentDetail Detail =
                BuildComponentDetail(
                    Actor,
                    Primitive,
                    Result.Warnings,
                    UniqueMeshPaths,
                    UniqueMaterialPaths,
                    NiagaraUnverifiedCounts
                );

            AllComponents.Add(MoveTemp(Detail));
        }
    }

    Result.ComponentsScanned = AllComponents.Num();

    // One bounded coverage warning per Niagara class whose
    // GetUsedMaterials returned empty at runtime.
    {
        TArray<FString> ClassPaths;
        NiagaraUnverifiedCounts.GetKeys(ClassPaths);
        ClassPaths.Sort();

        for (const FString& ClassPath : ClassPaths)
        {
            AddWarning(
                Result.Warnings,
                TEXT("TRANSLUCENCY_MATERIAL_COVERAGE_UNVERIFIED"),
                FString::Printf(
                    TEXT(
                        "%s: GetUsedMaterials returned no "
                        "verifiable material facts for %d loaded "
                        "component(s); Niagara renderer-level "
                        "material coverage is partial"
                    ),
                    *ClassPath,
                    NiagaraUnverifiedCounts[ClassPath]
                )
            );
        }
    }

    // --------------------------------------------------
    // Coverage
    // --------------------------------------------------

    Result.Coverage.PrimitiveScanScope =
        TEXT("loaded_scene_UPrimitiveComponent");

    {
        const bool bNiagaraPartial =
            NiagaraUnverifiedCounts.Num() > 0;

        Result.Coverage.NiagaraMaterialCoverageStatus =
            bNiagaraPartial
                ? TEXT("partial")
                : TEXT("verified");

        Result.Coverage.MaterialCoverageStatus =
            bNiagaraPartial
                ? TEXT("partial")
                : TEXT("verified");
    }

    Result.Coverage.Notes.Add(
        TEXT(
            "A generic primitive with no enumerated material is "
            "not automatically an error."
        )
    );

    Result.Coverage.Notes.Add(
        TEXT(
            "Niagara renderer-level material coverage is not "
            "verified when GetUsedMaterials returns empty."
        )
    );

    Result.Coverage.Notes.Add(
        TEXT(
            "configuredTranslucencyCandidate counts only "
            "components with directly verified Surface "
            "translucent material facts."
        )
    );


    // --------------------------------------------------
    // Summary (based on the FULL scan, never truncated)
    // --------------------------------------------------

    for (const FTATranslucencyComponentDetail& Detail :
         AllComponents)
    {
        ++Result.Summary.ScannedPrimitiveComponentCount;

        if (Detail.Materials.Num() > 0)
        {
            ++Result.Summary.MaterialBearingPrimitiveCount;
        }

        // Gate-rejection reasons (can overlap; never summed).
        if (!Detail.Registered)
        {
            ++Result.Summary
                .TranslucencyCandidateRejectionBreakdown
                .NotRegistered;
        }

        if (!Detail.Visible)
        {
            ++Result.Summary
                .TranslucencyCandidateRejectionBreakdown
                .NotVisible;
        }

        if (!Detail.MaterialFeatures.AnySurfaceTranslucent)
        {
            ++Result.Summary
                .TranslucencyCandidateRejectionBreakdown
                .NoSurfaceTranslucentMaterial;
        }

        // Category counts (mutually exclusive; sum equals
        // scannedRenderablePrimitiveCount).
        if (Detail.ComponentCategory == TEXT("LandscapeGrass"))
        {
            ++Result.Summary.LandscapeGrassComponentCount;
        }
        else if (Detail.ComponentCategory == TEXT("Foliage"))
        {
            ++Result.Summary.FoliageComponentCount;
        }
        else if (Detail.ComponentCategory ==
                 TEXT("PCGProceduralISM"))
        {
            ++Result.Summary.PcgProceduralISMComponentCount;
        }
        else if (Detail.ComponentCategory == TEXT("HISM"))
        {
            ++Result.Summary.HismComponentCount;
        }
        else if (Detail.ComponentCategory == TEXT("ISM"))
        {
            ++Result.Summary.IsmComponentCount;
        }
        else if (Detail.ComponentCategory ==
                 TEXT("SkeletalMesh"))
        {
            ++Result.Summary.SkeletalMeshComponentCount;
        }
        else if (Detail.ComponentCategory ==
                 TEXT("StaticMesh"))
        {
            ++Result.Summary.StaticMeshComponentCount;
        }
        else if (Detail.ComponentCategory == TEXT("Niagara"))
        {
            ++Result.Summary.NiagaraComponentCount;
        }
        else
        {
            ++Result.Summary.OtherPrimitiveComponentCount;
        }

        // Translucency configuration gate.
        if (Detail.TranslucencyRelevance
                .ConfiguredTranslucencyCandidate.bHasValue &&
            Detail.TranslucencyRelevance
                .ConfiguredTranslucencyCandidate.Value)
        {
            ++Result.Summary
                .ConfiguredTranslucencyCandidateCount;
        }

        if (Detail.MaterialFeatures.AnySurfaceTranslucent)
        {
            ++Result.Summary.SurfaceTranslucentComponentCount;
        }

        if (Detail.TranslucencyRelevance.IsTranslucentOnly)
        {
            ++Result.Summary.TranslucentOnlyComponentCount;
        }

        if (Detail.TranslucencyRelevance.IsMixedSurface)
        {
            ++Result.Summary
                .MixedOpaqueOrMaskedAndTranslucentComponentCount;
        }

        if (Detail.MaterialFeatures.AnyTwoSidedTranslucent)
        {
            ++Result.Summary.TwoSidedTranslucentComponentCount;
        }

        if (Detail.MaterialFeatures.AnyWPOTranslucent)
        {
            ++Result.Summary.WpoTranslucentComponentCount;
        }

        if (Detail.MaterialFeatures.AnySurfaceTranslucent &&
            Detail.CastShadow)
        {
            ++Result.Summary
                .ShadowCastingTranslucentComponentCount;
        }

        if (Detail.MaterialFeatures
                .AnySingleLayerWater.bHasValue &&
            Detail.MaterialFeatures
                .AnySingleLayerWater.Value)
        {
            ++Result.Summary.SingleLayerWaterComponentCount;
        }

        if (Detail.TranslucencySortPriority.bHasValue &&
            Detail.TranslucencySortPriority.Value != 0)
        {
            ++Result.Summary
                .NonZeroTranslucencySortPriorityComponentCount;
        }

        if (Detail.MaterialFeatures
                .AnyDisableDepthTestTranslucent.bHasValue &&
            Detail.MaterialFeatures
                .AnyDisableDepthTestTranslucent.Value)
        {
            ++Result.Summary
                .DisableDepthTestTranslucentComponentCount;
        }

        // Instance totals. The three kinds are NEVER summed.
        if (Detail.LogicalInstanceCount.bHasValue)
        {
            Result.Summary.TotalLogicalInstances +=
                Detail.LogicalInstanceCount.Value;
        }

        if (Detail.RenderInstanceCount.bHasValue)
        {
            Result.Summary.TotalRenderInstances +=
                Detail.RenderInstanceCount.Value;
        }

        if (Detail.ProceduralInstanceCount.bHasValue)
        {
            Result.Summary.TotalProceduralInstances +=
                Detail.ProceduralInstanceCount.Value;
        }
    }

    Result.Summary.UniqueMeshCount =
        UniqueMeshPaths.Num();

    Result.Summary.UniqueMaterialCount =
        UniqueMaterialPaths.Num();

    // ------------------------------------------------
    // Blend-mode / translucency-pass breakdowns.
    //
    // blendModeBreakdown: raw breakdown across ALL resolved
    // material slots of ALL domains.
    // surfaceTranslucentBlendModeBreakdown: Surface-domain
    // translucent-family slots only.
    // translucencyPassBreakdown: Surface-domain
    // translucent-family slots only, by resolved
    // TranslucencyPass.
    // componentCount = a component counts once per mode/pass;
    // materialSlotCount = per slot.
    // ------------------------------------------------

    Result.Summary.BlendModeBreakdownScope =
        TEXT("all_resolved_material_slots_all_domains");

    Result.Summary.TranslucencyPassBreakdownScope =
        TEXT("surface_translucent_material_slots");

    {
        TMap<FString, int32> BlendModeSlotCounts;
        TMap<FString, int32> BlendModeComponentCounts;
        TMap<FString, int32> SurfaceTransSlotCounts;
        TMap<FString, int32> SurfaceTransComponentCounts;
        TMap<FString, int32> PassSlotCounts;
        TMap<FString, int32> PassComponentCounts;
        int32 SurfaceTransSlotTotal = 0;
        int32 PassUnknownSlotTotal = 0;

        for (const FTATranslucencyComponentDetail& Detail :
             AllComponents)
        {
            TSet<FString> ComponentBlendModes;
            TSet<FString> ComponentSurfaceTransModes;
            TSet<FString> ComponentPasses;

            for (const FTATranslucencyMaterialInfo& Info :
                 Detail.Materials)
            {
                // Raw breakdown: every resolved slot, every
                // domain.
                if (!Info.BlendMode.IsEmpty())
                {
                    BlendModeSlotCounts.FindOrAdd(
                        Info.BlendMode
                    ) += 1;

                    ComponentBlendModes.Add(
                        Info.BlendMode
                    );
                }

                const bool bSurfaceTranslucent =
                    Info.IsSurface &&
                    Info.IsTranslucentBlendMode;

                if (!bSurfaceTranslucent)
                {
                    continue;
                }

                ++SurfaceTransSlotTotal;

                if (!Info.BlendMode.IsEmpty())
                {
                    SurfaceTransSlotCounts.FindOrAdd(
                        Info.BlendMode
                    ) += 1;

                    ComponentSurfaceTransModes.Add(
                        Info.BlendMode
                    );
                }

                if (!Info.TranslucencyPass.IsEmpty())
                {
                    PassSlotCounts.FindOrAdd(
                        Info.TranslucencyPass
                    ) += 1;

                    ComponentPasses.Add(
                        Info.TranslucencyPass
                    );
                }
                else
                {
                    ++PassUnknownSlotTotal;
                }
            }

            for (const FString& Mode :
                 ComponentBlendModes)
            {
                BlendModeComponentCounts.FindOrAdd(
                    Mode
                ) += 1;
            }

            for (const FString& Mode :
                 ComponentSurfaceTransModes)
            {
                SurfaceTransComponentCounts.FindOrAdd(
                    Mode
                ) += 1;
            }

            for (const FString& Pass : ComponentPasses)
            {
                PassComponentCounts.FindOrAdd(Pass) += 1;
            }
        }

        Result.Summary.SurfaceTranslucentMaterialSlotCount =
            SurfaceTransSlotTotal;

        Result.Summary.TranslucencyPassUnknownMaterialSlotCount =
            PassUnknownSlotTotal;

        // Raw breakdown rows.
        {
            TArray<FString> Names;
            BlendModeSlotCounts.GetKeys(Names);
            Names.Sort();

            for (const FString& Name : Names)
            {
                FTATranslucencyBreakdownEntry Entry;
                Entry.Name = Name;
                Entry.ComponentCount =
                    BlendModeComponentCounts[Name];
                Entry.MaterialSlotCount =
                    BlendModeSlotCounts[Name];

                Result.Summary.BlendModeBreakdown.Add(
                    MoveTemp(Entry)
                );
            }
        }

        // Surface-translucent blend-mode rows.
        {
            TArray<FString> Names;
            SurfaceTransSlotCounts.GetKeys(Names);
            Names.Sort();

            for (const FString& Name : Names)
            {
                FTATranslucencyBreakdownEntry Entry;
                Entry.Name = Name;
                Entry.ComponentCount =
                    SurfaceTransComponentCounts[Name];
                Entry.MaterialSlotCount =
                    SurfaceTransSlotCounts[Name];

                Result.Summary
                    .SurfaceTranslucentBlendModeBreakdown
                    .Add(MoveTemp(Entry));
            }
        }

        // Surface-translucent pass rows.
        {
            TArray<FString> Names;
            PassSlotCounts.GetKeys(Names);
            Names.Sort();

            for (const FString& Name : Names)
            {
                FTATranslucencyBreakdownEntry Entry;
                Entry.Name = Name;
                Entry.ComponentCount =
                    PassComponentCounts[Name];
                Entry.MaterialSlotCount =
                    PassSlotCounts[Name];

                Result.Summary
                    .TranslucencyPassBreakdown
                    .Add(MoveTemp(Entry));
            }
        }
    }


    // --------------------------------------------------
    // Candidate buckets (deterministic, capped)
    // --------------------------------------------------

    // topByInstanceCount: instanceRankingValue desc.
    {
        TArray<int32> Indices;

        Indices.Reserve(AllComponents.Num());

        for (int32 Index = 0;
             Index < AllComponents.Num();
             ++Index)
        {
            Indices.Add(Index);
        }

        Indices.Sort(
            [&AllComponents](
                int32 IndexA,
                int32 IndexB)
            {
                const FTATranslucencyComponentDetail& A =
                    AllComponents[IndexA];

                const FTATranslucencyComponentDetail& B =
                    AllComponents[IndexB];

                FString SourceA;
                FString SourceB;

                const int32 ValueA =
                    GetInstanceRankingValue(A, SourceA);

                const int32 ValueB =
                    GetInstanceRankingValue(B, SourceB);

                if (ValueA != ValueB)
                {
                    return ValueA > ValueB;
                }

                return ComponentNameLess(A, B);
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.TopByInstanceCount =
            IndicesToEntries(Indices, AllComponents);
    }

    // topByLOD0TriangleCount: LOD 0 triangle count desc;
    // components without a valid LOD 0 count are excluded
    // (null mesh excluded only from this bucket).
    {
        TArray<int32> Indices;

        Indices.Reserve(AllComponents.Num());

        for (int32 Index = 0;
             Index < AllComponents.Num();
             ++Index)
        {
            if (AllComponents[Index]
                    .Lod.Lod0TriangleCount.bHasValue)
            {
                Indices.Add(Index);
            }
        }

        Indices.Sort(
            [&AllComponents](
                int32 IndexA,
                int32 IndexB)
            {
                const int32 KeyA =
                    AllComponents[IndexA]
                        .Lod.Lod0TriangleCount.Value;

                const int32 KeyB =
                    AllComponents[IndexB]
                        .Lod.Lod0TriangleCount.Value;

                if (KeyA != KeyB)
                {
                    return KeyA > KeyB;
                }

                return ComponentNameLess(
                    AllComponents[IndexA],
                    AllComponents[IndexB]
                );
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.TopByLOD0TriangleCount =
            IndicesToEntries(Indices, AllComponents);
    }

    // topByBoundsSize: bounds diagonal desc.
    {
        TArray<int32> Indices;

        Indices.Reserve(AllComponents.Num());

        for (int32 Index = 0;
             Index < AllComponents.Num();
             ++Index)
        {
            Indices.Add(Index);
        }

        Indices.Sort(
            [&AllComponents](
                int32 IndexA,
                int32 IndexB)
            {
                const float DiagonalA =
                    AllComponents[IndexA]
                        .BoundsSizeMeters
                        .Size();

                const float DiagonalB =
                    AllComponents[IndexB]
                        .BoundsSizeMeters
                        .Size();

                if (DiagonalA != DiagonalB)
                {
                    return DiagonalA > DiagonalB;
                }

                return ComponentNameLess(
                    AllComponents[IndexA],
                    AllComponents[IndexB]
                );
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.TopByBoundsSize =
            IndicesToEntries(Indices, AllComponents);
    }

    // topByMaterialSlotCount: material slot count desc.
    {
        TArray<int32> Indices;

        Indices.Reserve(AllComponents.Num());

        for (int32 Index = 0;
             Index < AllComponents.Num();
             ++Index)
        {
            Indices.Add(Index);
        }

        Indices.Sort(
            [&AllComponents](
                int32 IndexA,
                int32 IndexB)
            {
                const int32 SlotsA =
                    AllComponents[IndexA].MaterialSlotCount;

                const int32 SlotsB =
                    AllComponents[IndexB].MaterialSlotCount;

                if (SlotsA != SlotsB)
                {
                    return SlotsA > SlotsB;
                }

                return ComponentNameLess(
                    AllComponents[IndexA],
                    AllComponents[IndexB]
                );
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.TopByMaterialSlotCount =
            IndicesToEntries(Indices, AllComponents);
    }

    // Filter buckets: alpha order, capped.
    auto BuildFilterBucket =
        [&](
            const TFunctionRef<
                bool(const FTATranslucencyComponentDetail&)>&
                Predicate,
            TArray<FTATranslucencyBucketEntry>& OutBucket)
        {
            TArray<int32> Indices;

            Indices.Reserve(AllComponents.Num());

            for (int32 Index = 0;
                 Index < AllComponents.Num();
                 ++Index)
            {
                if (Predicate(AllComponents[Index]))
                {
                    Indices.Add(Index);
                }
            }

            Indices.Sort(
                [&AllComponents](
                    int32 IndexA,
                    int32 IndexB)
                {
                    return ComponentNameLess(
                        AllComponents[IndexA],
                        AllComponents[IndexB]
                    );
                }
            );

            CapBucket(
                Indices,
                Result.CandidateBucketsTruncated
            );

            OutBucket =
                IndicesToEntries(Indices, AllComponents);
        };

    BuildFilterBucket(
        [](const FTATranslucencyComponentDetail& C)
        {
            return C.TranslucencyRelevance
                       .ConfiguredTranslucencyCandidate
                       .bHasValue &&
                C.TranslucencyRelevance
                    .ConfiguredTranslucencyCandidate
                    .Value;
        },
        Result.CandidateBuckets
            .ConfiguredTranslucencyCandidates
    );

    BuildFilterBucket(
        [](const FTATranslucencyComponentDetail& C)
        {
            return C.TranslucencyRelevance
                .IsTranslucentOnly;
        },
        Result.CandidateBuckets.TranslucentOnlyComponents
    );

    BuildFilterBucket(
        [](const FTATranslucencyComponentDetail& C)
        {
            return C.TranslucencyRelevance
                .IsMixedSurface;
        },
        Result.CandidateBuckets
            .MixedOpaqueOrMaskedAndTranslucentComponents
    );

    BuildFilterBucket(
        [](const FTATranslucencyComponentDetail& C)
        {
            return C.MaterialFeatures
                .AnyTwoSidedTranslucent;
        },
        Result.CandidateBuckets
            .TwoSidedTranslucentComponents
    );

    BuildFilterBucket(
        [](const FTATranslucencyComponentDetail& C)
        {
            return C.MaterialFeatures
                .AnyWPOTranslucent;
        },
        Result.CandidateBuckets.WpoTranslucentComponents
    );

    BuildFilterBucket(
        [](const FTATranslucencyComponentDetail& C)
        {
            return C.MaterialFeatures.AnySurfaceTranslucent &&
                C.CastShadow;
        },
        Result.CandidateBuckets
            .ShadowCastingTranslucentComponents
    );

    // nonZeroTranslucencySortPriorityComponents:
    // priority desc (deterministic; the priority magnitude is
    // NOT a performance ranking).
    {
        TArray<int32> Indices;

        Indices.Reserve(AllComponents.Num());

        for (int32 Index = 0;
             Index < AllComponents.Num();
             ++Index)
        {
            if (AllComponents[Index]
                    .TranslucencySortPriority.bHasValue &&
                AllComponents[Index]
                    .TranslucencySortPriority.Value != 0)
            {
                Indices.Add(Index);
            }
        }

        Indices.Sort(
            [&AllComponents](
                int32 IndexA,
                int32 IndexB)
            {
                const int32 PriorityA =
                    AllComponents[IndexA]
                        .TranslucencySortPriority.Value;

                const int32 PriorityB =
                    AllComponents[IndexB]
                        .TranslucencySortPriority.Value;

                if (PriorityA != PriorityB)
                {
                    return PriorityA > PriorityB;
                }

                return ComponentNameLess(
                    AllComponents[IndexA],
                    AllComponents[IndexB]
                );
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets
            .NonZeroTranslucencySortPriorityComponents =
                IndicesToEntries(Indices, AllComponents);
    }

    BuildFilterBucket(
        [](const FTATranslucencyComponentDetail& C)
        {
            return C.MaterialFeatures.AnyAdditive;
        },
        Result.CandidateBuckets.AdditiveComponents
    );

    BuildFilterBucket(
        [](const FTATranslucencyComponentDetail& C)
        {
            return C.MaterialFeatures.AnyModulate;
        },
        Result.CandidateBuckets.ModulateComponents
    );

    BuildFilterBucket(
        [](const FTATranslucencyComponentDetail& C)
        {
            return C.MaterialFeatures.AnyAlphaComposite;
        },
        Result.CandidateBuckets.AlphaCompositeComponents
    );

    BuildFilterBucket(
        [](const FTATranslucencyComponentDetail& C)
        {
            return C.MaterialFeatures.AnyAlphaHoldout;
        },
        Result.CandidateBuckets.AlphaHoldoutComponents
    );

    BuildFilterBucket(
        [](const FTATranslucencyComponentDetail& C)
        {
            return C.MaterialFeatures
                       .AnyDisableDepthTestTranslucent
                       .bHasValue &&
                C.MaterialFeatures
                    .AnyDisableDepthTestTranslucent
                    .Value;
        },
        Result.CandidateBuckets
            .DisableDepthTestTranslucentComponents
    );


    // --------------------------------------------------
    // Details (sorted, capped) + truncation flags
    // --------------------------------------------------

    TArray<FTATranslucencyComponentDetail> SortedDetails =
        AllComponents;

    SortedDetails.Sort(
        [](const FTATranslucencyComponentDetail& A,
           const FTATranslucencyComponentDetail& B)
        {
            return ComponentNameLess(A, B);
        }
    );

    Result.ComponentDetailsTruncated =
        SortedDetails.Num() >
        MaxTranslucencyDetailsHardLimit;

    if (Result.ComponentDetailsTruncated)
    {
        SortedDetails.SetNum(
            MaxTranslucencyDetailsHardLimit
        );
    }

    Result.Components.Details =
        MoveTemp(SortedDetails);


    // --------------------------------------------------
    // Success
    // --------------------------------------------------

    Result.bSuccess = true;

    Result.Message =
        FString::Printf(
            TEXT(
                "Scanned %d loaded-scene primitive "
                "component(s); %d were material-bearing; "
                "found %d loaded-scene configured translucency "
                "candidate(s)."
            ),
            Result.Summary
                .ScannedPrimitiveComponentCount,
            Result.Summary
                .MaterialBearingPrimitiveCount,
            Result.Summary
                .ConfiguredTranslucencyCandidateCount
        );

    return Result;
}


// --------------------------------------------------------------
// GetPostProcessRenderSummary()
//
// Loaded-scene PostProcess configuration facts only: volumes,
// loaded camera settings sources, weighted blendables and
// MD_PostProcess material facts. No RenderDoc facts, no
// current-frame pass action lists, no timing, no bottleneck
// verdicts. The current capture camera is never guessed.
// --------------------------------------------------------------

namespace TAPostProcessPrivate
{
    static constexpr int32 MaxPostProcessBucketEntries = 20;
    static constexpr int32 MaxPostProcessDetailsHardLimit = 32;


    static FTANullableBoolean MakeNullableBoolean(bool bValue)
    {
        FTANullableBoolean Result;
        Result.bHasValue = true;
        Result.Value = bValue;
        return Result;
    }


    static FTANullableInt32 MakeNullableInt32(int32 Value)
    {
        FTANullableInt32 Result;
        Result.bHasValue = true;
        Result.Value = Value;
        return Result;
    }


    static FTANullableFloat32 MakeNullableFloat32(float Value)
    {
        FTANullableFloat32 Result;
        Result.bHasValue = true;
        Result.Value = Value;
        return Result;
    }


    static void AddWarning(
        TArray<FString>& Warnings,
        const TCHAR* Code,
        const FString& Detail)
    {
        Warnings.Add(
            FString::Printf(
                TEXT("%s: %s"),
                Code,
                *Detail
            )
        );
    }


    // --------------------------------------------------
    // Supported override whitelist.
    //
    // Only these FPostProcessSettings fields are examined
    // (verified UE 5.8.1 Scene.h bOverride_* bitfields + their
    // value fields). An enabled bOverride_* bit is a settings
    // configuration fact, never proof of effect cost.
    // --------------------------------------------------

    // (FieldName, Category, ValueText) — the macro checks
    // Settings.bOverride_<Name> and emits the serialized value.
    // Bitfields cannot be addressed generically, so each field is
    // expanded explicitly; the compiler verifies every name.
#define TA_PP_OVERRIDE_FIELD(FieldName, CategoryName, ValueExpr) \
    if (Settings.bOverride_##FieldName) \
    { \
        FTAPostProcessOverrideEntry Entry; \
        Entry.Name = TEXT(#FieldName); \
        Entry.Category = TEXT(CategoryName); \
        Entry.Value = ValueExpr; \
        Out.Overrides.Add(MoveTemp(Entry)); \
    }


    static void CollectOverrideFacts(
        const FPostProcessSettings& Settings,
        FTAPostProcessSettingsFacts& Out,
        TArray<FString>& Warnings,
        const FString& SourceLabel)
    {
        Out.Overrides.Reset();
        Out.OverrideCategories.Reset();
        Out.OverrideCount = 0;

        // Verified UE 5.8.1 whitelist (Scene.h). Enum values are
        // serialized as raw enum names, vectors via ToString().
        TA_PP_OVERRIDE_FIELD(
            AutoExposureMethod, "Exposure",
            ([&Settings]() -> FString
            {
                const UEnum* Enum = StaticEnum<EAutoExposureMethod>();
                return Enum
                    ? Enum->GetNameStringByValue(
                          int64(Settings.AutoExposureMethod.GetValue()))
                    : TEXT("");
            })()
        );

        TA_PP_OVERRIDE_FIELD(
            AutoExposureBias, "Exposure",
            FString::SanitizeFloat(Settings.AutoExposureBias)
        );

        TA_PP_OVERRIDE_FIELD(
            BloomIntensity, "Bloom",
            FString::SanitizeFloat(Settings.BloomIntensity)
        );

        TA_PP_OVERRIDE_FIELD(
            BloomThreshold, "Bloom",
            FString::SanitizeFloat(Settings.BloomThreshold)
        );

        TA_PP_OVERRIDE_FIELD(
            DepthOfFieldFstop, "DepthOfField",
            FString::SanitizeFloat(Settings.DepthOfFieldFstop)
        );

        TA_PP_OVERRIDE_FIELD(
            DepthOfFieldFocalDistance, "DepthOfField",
            FString::SanitizeFloat(Settings.DepthOfFieldFocalDistance)
        );

        TA_PP_OVERRIDE_FIELD(
            MotionBlurAmount, "MotionBlur",
            FString::SanitizeFloat(Settings.MotionBlurAmount)
        );

        TA_PP_OVERRIDE_FIELD(
            MotionBlurMax, "MotionBlur",
            FString::SanitizeFloat(Settings.MotionBlurMax)
        );

        TA_PP_OVERRIDE_FIELD(
            VignetteIntensity, "Vignette",
            FString::SanitizeFloat(Settings.VignetteIntensity)
        );

        TA_PP_OVERRIDE_FIELD(
            SceneFringeIntensity, "ChromaticAberration",
            FString::SanitizeFloat(Settings.SceneFringeIntensity)
        );

        TA_PP_OVERRIDE_FIELD(
            ColorSaturation, "ColorGrading",
            Settings.ColorSaturation.ToString()
        );

        TA_PP_OVERRIDE_FIELD(
            ColorContrast, "ColorGrading",
            Settings.ColorContrast.ToString()
        );

        TA_PP_OVERRIDE_FIELD(
            ColorGamma, "ColorGrading",
            Settings.ColorGamma.ToString()
        );

        TA_PP_OVERRIDE_FIELD(
            FilmSlope, "Film",
            FString::SanitizeFloat(Settings.FilmSlope)
        );

        TA_PP_OVERRIDE_FIELD(
            FilmToe, "Film",
            FString::SanitizeFloat(Settings.FilmToe)
        );

        TA_PP_OVERRIDE_FIELD(
            FilmShoulder, "Film",
            FString::SanitizeFloat(Settings.FilmShoulder)
        );

        TA_PP_OVERRIDE_FIELD(
            WhiteTemp, "WhiteBalance",
            FString::SanitizeFloat(Settings.WhiteTemp)
        );

        TA_PP_OVERRIDE_FIELD(
            WhiteTint, "WhiteBalance",
            FString::SanitizeFloat(Settings.WhiteTint)
        );

        Out.OverrideCount = Out.Overrides.Num();

        // Deduplicated categories in deterministic order.
        TSet<FString> Categories;
        for (const FTAPostProcessOverrideEntry& Entry : Out.Overrides)
        {
            Categories.Add(Entry.Category);
        }

        TArray<FString> SortedCategories = Categories.Array();
        SortedCategories.Sort();
        Out.OverrideCategories = MoveTemp(SortedCategories);
    }

#undef TA_PP_OVERRIDE_FIELD


    // --------------------------------------------------
    // Blendable enumeration (WeightedBlendables.Array)
    // --------------------------------------------------

    static void BuildBlendables(
        const FPostProcessSettings& Settings,
        FTAPostProcessSourceDetail& Detail,
        TArray<FString>& Warnings,
        TSet<FString>& UniquePostProcessMaterialPaths)
    {
        Detail.WeightedBlendables.Reset();
        Detail.WeightedBlendableCount = 0;
        Detail.PostProcessMaterialCount = 0;

        for (const FWeightedBlendable& Blendable :
             Settings.WeightedBlendables.Array)
        {
            FTAPostProcessBlendableEntry Entry;

            Entry.Weight = Blendable.Weight;

            const UObject* Object = Blendable.Object.Get();

            if (!IsValid(Object))
            {
                AddWarning(
                    Warnings,
                    TEXT("POSTPROCESS_BLENDABLE_QUERY_FAILED"),
                    FString::Printf(
                        TEXT(
                            "%s: weighted blendable object is null"
                        ),
                        *Detail.ActorLabel
                    )
                );

                Detail.WeightedBlendables.Add(MoveTemp(Entry));
                ++Detail.WeightedBlendableCount;
                continue;
            }

            Entry.ObjectName = Object->GetName();

            Entry.ObjectClass = Object->GetClass()
                ? Object->GetClass()->GetPathName()
                : TEXT("");

            const UMaterialInterface* Material =
                Cast<UMaterialInterface>(Object);

            Entry.IsMaterialInterface = IsValid(Material);

            if (Entry.IsMaterialInterface)
            {
                Entry.MaterialName = Material->GetName();
                Entry.MaterialPath = Material->GetPathName();

                FString DomainString;
                EMaterialDomain DomainValue = MD_MAX;

                const bool bHasDomain =
                    TABasePassPrivate::ResolveMaterialDomain(
                        Material,
                        DomainString,
                        DomainValue
                    );

                Entry.MaterialDomain = DomainString;

                if (!bHasDomain)
                {
                    AddWarning(
                        Warnings,
                        TEXT("POSTPROCESS_MATERIAL_QUERY_FAILED"),
                        FString::Printf(
                            TEXT(
                                "%s: blendable material %s domain "
                                "cannot be resolved"
                            ),
                            *Detail.ActorLabel,
                            *Entry.MaterialName
                        )
                    );
                }
                else
                {
                    // Value-based domain check only — never the
                    // material name.
                    Entry.IsPostProcessMaterial =
                        MakeNullableBoolean(
                            DomainValue == MD_PostProcess
                        );
                }

                // Verified UE 5.8.1 API:
                // UMaterialInterface::GetBlendableLocation(const
                // UMaterial*) / GetBlendablePriority(const
                // UMaterial*); EBlendableLocation enum in
                // BlendableInterface.h.
                const EBlendableLocation Location =
                    Material->GetBlendableLocation(
                        Material->GetMaterial()
                    );

                const UEnum* LocationEnum =
                    StaticEnum<EBlendableLocation>();

                Entry.PostProcessLocation = LocationEnum
                    ? LocationEnum->GetNameStringByValue(
                          int64(Location)
                      )
                    : TEXT("");

                Entry.BlendablePriority =
                    MakeNullableInt32(
                        Material->GetBlendablePriority(
                            Material->GetMaterial()
                        )
                    );

                if (Entry.IsPostProcessMaterial.bHasValue &&
                    Entry.IsPostProcessMaterial.Value)
                {
                    ++Detail.PostProcessMaterialCount;
                    UniquePostProcessMaterialPaths.Add(
                        Entry.MaterialPath
                    );
                }
            }

            Detail.WeightedBlendables.Add(MoveTemp(Entry));
            ++Detail.WeightedBlendableCount;
        }
    }


    // --------------------------------------------------
    // Source detail builder (volume / camera)
    // --------------------------------------------------

    static FTAPostProcessSourceDetail BuildSourceDetail(
        const AActor* Actor,
        const FString& SourceType,
        const FString& ComponentName,
        const FString& ComponentClass,
        bool bEnabled,
        const FPostProcessSettings& Settings,
        const FTANullableBoolean& Unbound,
        const FTANullableFloat32& Priority,
        const FTANullableFloat32& BlendRadius,
        const FTANullableFloat32& BlendWeight,
        const FTANullableFloat32& CameraBlendWeight,
        TArray<FString>& Warnings,
        TSet<FString>& UniquePostProcessMaterialPaths)
    {
        FTAPostProcessSourceDetail Detail;

        Detail.SourceType = SourceType;

        Detail.ActorLabel = Actor->GetActorLabel();

        Detail.ActorClass = Actor->GetClass()
            ? Actor->GetClass()->GetPathName()
            : TEXT("");

        Detail.ComponentName = ComponentName;
        Detail.ComponentClass = ComponentClass;

        Detail.Enabled = bEnabled;

        Detail.Unbound = Unbound;
        Detail.Priority = Priority;
        Detail.BlendRadius = BlendRadius;
        Detail.BlendWeight = BlendWeight;
        Detail.CameraPostProcessBlendWeight = CameraBlendWeight;

        // Always "unknown": no deterministic capture-camera
        // identity exists.
        Detail.CurrentCaptureApplicability =
            TEXT("unknown");

        CollectOverrideFacts(
            Settings,
            Detail.SettingsFacts,
            Warnings,
            Detail.ActorLabel
        );

        BuildBlendables(
            Settings,
            Detail,
            Warnings,
            UniquePostProcessMaterialPaths
        );

        return Detail;
    }


    // Fully deterministic tiebreak for equal sort keys.
    static bool SourceLess(
        const FTAPostProcessSourceDetail& A,
        const FTAPostProcessSourceDetail& B)
    {
        if (A.ActorLabel != B.ActorLabel)
        {
            return A.ActorLabel < B.ActorLabel;
        }

        return A.ComponentName < B.ComponentName;
    }


    static FTAPostProcessBucketEntry BuildBucketEntry(
        const FTAPostProcessSourceDetail& Detail)
    {
        FTAPostProcessBucketEntry Entry;

        Entry.SourceType = Detail.SourceType;
        Entry.ActorLabel = Detail.ActorLabel;
        Entry.ComponentName = Detail.ComponentName;
        Entry.Enabled = Detail.Enabled;
        Entry.Unbound = Detail.Unbound;
        Entry.Priority = Detail.Priority;
        Entry.BlendRadius = Detail.BlendRadius;
        Entry.BlendWeight = Detail.BlendWeight;
        Entry.CameraPostProcessBlendWeight =
            Detail.CameraPostProcessBlendWeight;
        Entry.OverrideCount = Detail.SettingsFacts.OverrideCount;
        Entry.OverrideCategories =
            Detail.SettingsFacts.OverrideCategories;
        Entry.WeightedBlendableCount =
            Detail.WeightedBlendableCount;
        Entry.PostProcessMaterialCount =
            Detail.PostProcessMaterialCount;
        Entry.CurrentCaptureApplicability =
            Detail.CurrentCaptureApplicability;

        return Entry;
    }


    static TArray<FTAPostProcessBucketEntry>
    IndicesToEntries(
        const TArray<int32>& Indices,
        const TArray<FTAPostProcessSourceDetail>& All)
    {
        TArray<FTAPostProcessBucketEntry> Entries;

        Entries.Reserve(Indices.Num());

        for (int32 Index : Indices)
        {
            Entries.Add(
                BuildBucketEntry(All[Index])
            );
        }

        return Entries;
    }


    static void CapBucket(
        TArray<int32>& Indices,
        bool& bOutTruncated)
    {
        if (Indices.Num() > MaxPostProcessBucketEntries)
        {
            Indices.SetNum(MaxPostProcessBucketEntries);
            bOutTruncated = true;
        }
    }


    // Max abs blendable weight of a source (deterministic
    // ordering helper only).
    static float GetMaxAbsBlendableWeight(
        const FTAPostProcessSourceDetail& Source)
    {
        float MaxAbs = 0.0f;

        for (const FTAPostProcessBlendableEntry& Entry :
             Source.WeightedBlendables)
        {
            MaxAbs = FMath::Max(
                MaxAbs,
                FMath::Abs(Entry.Weight)
            );
        }

        return MaxAbs;
    }
}


FTAPostProcessRenderResult
UTASceneRenderToolset::GetPostProcessRenderSummary()
{
    using namespace TAPostProcessPrivate;

    FTAPostProcessRenderResult Result;


    // --------------------------------------------------
    // Editor / World
    // --------------------------------------------------

    if (!GEditor)
    {
        Result.Message = TEXT("GEditor is unavailable.");
        return Result;
    }

    UWorld* World = GEditor->GetEditorWorldContext(false).World();

    if (!World)
    {
        Result.Message = TEXT("Editor World is unavailable.");
        return Result;
    }


    // --------------------------------------------------
    // Context
    // --------------------------------------------------

    Result.SchemaVersion = 1;

    if (World->GetPackage())
    {
        Result.Context.LevelPackage =
            World->GetPackage()->GetName();
    }

    Result.Context.WorldName = World->GetName();

    {
        FString FeatureLevelName;

        GetFeatureLevelName(
            GMaxRHIFeatureLevel,
            FeatureLevelName
        );

        Result.Context.FeatureLevel =
            FeatureLevelName;
    }

    Result.Context.ShaderPlatform =
        GEditor
            ->GetActiveShaderPlatformFriendlyName()
            .ToString();


    // --------------------------------------------------
    // Coverage
    // --------------------------------------------------

    // Verified UE 5.8.1 public API: APostProcessVolume fields,
    // UCameraComponent::PostProcessSettings /
    // PostProcessBlendWeight, FWeightedBlendables.Array.
    Result.Coverage.VolumeCoverageStatus =
        TEXT("verified");

    // Camera settings are enumerable, but that does NOT identify
    // the capture camera.
    Result.Coverage.CameraPostProcessCoverageStatus =
        TEXT("verified_configuration");

    Result.Coverage.WeightedBlendableCoverageStatus =
        TEXT("verified");

    Result.Coverage.CurrentCaptureCameraKnown = false;

    Result.Coverage.Notes.Add(
        TEXT(
            "verified_configuration means the loaded camera "
            "settings are enumerable; it is not a verified "
            "capture-camera identity."
        )
    );

    Result.Coverage.Notes.Add(
        TEXT(
            "The current capture camera is unknown: it is never "
            "guessed from the selected camera, the first camera "
            "actor or the PlayerCameraManager."
        )
    );

    Result.Coverage.Notes.Add(
        TEXT(
            "Enabled bOverride_* fields are settings "
            "configuration facts, not proof that an effect "
            "contributes measurable GPU cost."
        )
    );


    // --------------------------------------------------
    // Semantics (fixed text)
    // --------------------------------------------------

    Result.Semantics.PostProcessSource =
        TEXT(
            "PostProcess source facts describe loaded-scene "
            "configuration, not current-frame PostProcessing "
            "participation."
        );

    Result.Semantics.Volume =
        TEXT(
            "Enabled/unbound/priority/blend settings are "
            "configuration facts; they do not prove current-frame "
            "influence without capture-camera correlation."
        );

    Result.Semantics.Camera =
        TEXT(
            "Loaded camera PostProcess settings do not prove that "
            "the camera is the active capture camera."
        );

    Result.Semantics.Override =
        TEXT(
            "An enabled bOverride_* field is a "
            "settings-configuration fact, not proof that the "
            "corresponding effect contributes measurable GPU "
            "cost."
        );

    Result.Semantics.OverrideCount =
        TEXT(
            "overrideCount counts supported explicit override "
            "fields. It is not an effect count, pass count or "
            "GPU-cost score."
        );

    Result.Semantics.WeightedBlendable =
        TEXT(
            "WeightedBlendable weight is a blend configuration "
            "fact, not GPU cost."
        );

    Result.Semantics.PostProcessMaterial =
        TEXT(
            "MD_PostProcess material configuration does not prove "
            "current-frame draw/dispatch participation."
        );

    Result.Semantics.Priority =
        TEXT(
            "PostProcessVolume Priority is blending/order "
            "configuration, not performance priority."
        );

    Result.Semantics.Bucket =
        TEXT(
            "Candidate buckets are representative configuration "
            "ordering, not GPU-cost ranking."
        );


    // --------------------------------------------------
    // Scene traversal (single pass over all PostProcess
    // configuration sources)
    // --------------------------------------------------

    TArray<FTAPostProcessSourceDetail> AllSources;

    TSet<FString> UniquePostProcessMaterialPaths;

    for (TActorIterator<AActor> It(World); It; ++It)
    {
        AActor* Actor = *It;

        if (!IsValid(Actor) || Actor->IsTemplate())
        {
            continue;
        }

        // ------------------------------------------------
        // Volume sources
        // ------------------------------------------------

        if (const APostProcessVolume* Volume =
                Cast<APostProcessVolume>(Actor))
        {
            AllSources.Add(
                BuildSourceDetail(
                    Actor,
                    TEXT("PostProcessVolume"),
                    TEXT(""),
                    TEXT(""),
                    Volume->bEnabled != 0,
                    Volume->Settings,
                    MakeNullableBoolean(
                        Volume->bUnbound != 0
                    ),
                    MakeNullableFloat32(Volume->Priority),
                    MakeNullableFloat32(Volume->BlendRadius),
                    MakeNullableFloat32(Volume->BlendWeight),
                    FTANullableFloat32(),
                    Result.Warnings,
                    UniquePostProcessMaterialPaths
                )
            );

            continue;
        }

        // ------------------------------------------------
        // Camera sources (per UCameraComponent)
        // ------------------------------------------------

        TInlineComponentArray<UActorComponent*> Components;
        Actor->GetComponents(Components);

        for (UActorComponent* ActorComponent : Components)
        {
            if (!IsValid(ActorComponent))
            {
                continue;
            }

            const UCameraComponent* CameraComponent =
                Cast<UCameraComponent>(ActorComponent);

            if (!CameraComponent)
            {
                continue;
            }

            AllSources.Add(
                BuildSourceDetail(
                    Actor,
                    TEXT("CameraComponent"),
                    CameraComponent->GetName(),
                    CameraComponent->GetClass()
                        ? CameraComponent->GetClass()
                            ->GetPathName()
                        : TEXT(""),
                    CameraComponent->IsActive(),
                    CameraComponent->PostProcessSettings,
                    FTANullableBoolean(),
                    FTANullableFloat32(),
                    FTANullableFloat32(),
                    FTANullableFloat32(),
                    MakeNullableFloat32(
                        CameraComponent
                            ->PostProcessBlendWeight
                    ),
                    Result.Warnings,
                    UniquePostProcessMaterialPaths
                )
            );
        }
    }

    Result.SourcesScanned = AllSources.Num();


    // --------------------------------------------------
    // Summary (based on the FULL scan, never truncated)
    // --------------------------------------------------

    for (const FTAPostProcessSourceDetail& Detail : AllSources)
    {
        ++Result.Summary.SettingsSourceCount;

        if (Detail.SourceType == TEXT("PostProcessVolume"))
        {
            ++Result.Summary.PostProcessVolumeCount;

            if (Detail.Enabled)
            {
                ++Result.Summary
                    .EnabledPostProcessVolumeCount;
            }
            else
            {
                ++Result.Summary
                    .DisabledPostProcessVolumeCount;
            }

            if (Detail.Unbound.bHasValue &&
                Detail.Unbound.Value)
            {
                ++Result.Summary
                    .UnboundPostProcessVolumeCount;
            }
            else if (Detail.Unbound.bHasValue)
            {
                ++Result.Summary
                    .BoundedPostProcessVolumeCount;
            }
        }
        else if (Detail.SourceType ==
                 TEXT("CameraComponent"))
        {
            ++Result.Summary.CameraComponentCount;

            if (Detail.CameraPostProcessBlendWeight.bHasValue &&
                Detail.CameraPostProcessBlendWeight.Value != 0.0f)
            {
                ++Result.Summary
                    .CameraWithNonZeroPostProcessBlendWeightCount;
            }
        }

        if (Detail.SettingsFacts.OverrideCount > 0)
        {
            ++Result.Summary
                .SettingsSourceWithOverridesCount;

            Result.Summary.TotalSupportedOverrideCount +=
                Detail.SettingsFacts.OverrideCount;
        }

        for (const FTAPostProcessBlendableEntry& Entry :
             Detail.WeightedBlendables)
        {
            ++Result.Summary.WeightedBlendableEntryCount;

            if (Entry.Weight != 0.0f)
            {
                ++Result.Summary
                    .NonZeroWeightedBlendableEntryCount;
            }

            if (Entry.IsPostProcessMaterial.bHasValue &&
                Entry.IsPostProcessMaterial.Value)
            {
                ++Result.Summary
                    .PostProcessMaterialEntryCount;
            }
            else
            {
                // Everything that is not an MD_PostProcess
                // material: non-material blendables and material
                // interfaces with other domains.
                ++Result.Summary.OtherBlendableEntryCount;
            }
        }
    }

    Result.Summary.UniquePostProcessMaterialCount =
        UniquePostProcessMaterialPaths.Num();

    // ------------------------------------------------
    // Breakdowns
    // ------------------------------------------------

    {
        TMap<FString, int32> CategorySourceCounts;
        TMap<FString, int32> CategoryFieldCounts;
        TMap<FString, int32> LocationSourceCounts;
        TMap<FString, int32> LocationEntryCounts;

        for (const FTAPostProcessSourceDetail& Detail : AllSources)
        {
            TSet<FString> SourceCategories;
            TSet<FString> SourceLocations;

            for (const FTAPostProcessOverrideEntry& Entry :
                 Detail.SettingsFacts.Overrides)
            {
                SourceCategories.Add(Entry.Category);
                CategoryFieldCounts.FindOrAdd(
                    Entry.Category
                ) += 1;
            }

            for (const FString& Category : SourceCategories)
            {
                CategorySourceCounts.FindOrAdd(
                    Category
                ) += 1;
            }

            for (const FTAPostProcessBlendableEntry& Entry :
                 Detail.WeightedBlendables)
            {
                if (Entry.IsPostProcessMaterial.bHasValue &&
                    Entry.IsPostProcessMaterial.Value &&
                    !Entry.PostProcessLocation.IsEmpty())
                {
                    SourceLocations.Add(
                        Entry.PostProcessLocation
                    );

                    LocationEntryCounts.FindOrAdd(
                        Entry.PostProcessLocation
                    ) += 1;
                }
            }

            for (const FString& Location : SourceLocations)
            {
                LocationSourceCounts.FindOrAdd(
                    Location
                ) += 1;
            }
        }

        TArray<FString> CategoryNames;
        CategorySourceCounts.GetKeys(CategoryNames);
        CategoryNames.Sort();

        for (const FString& Name : CategoryNames)
        {
            FTAPostProcessBreakdownEntry Entry;
            Entry.Name = Name;
            Entry.SourceCount = CategorySourceCounts[Name];
            Entry.EntryCount = CategoryFieldCounts[Name];

            Result.Summary.OverrideCategoryBreakdown.Add(
                MoveTemp(Entry)
            );
        }

        TArray<FString> LocationNames;
        LocationSourceCounts.GetKeys(LocationNames);
        LocationNames.Sort();

        for (const FString& Name : LocationNames)
        {
            FTAPostProcessBreakdownEntry Entry;
            Entry.Name = Name;
            Entry.SourceCount = LocationSourceCounts[Name];
            Entry.EntryCount = LocationEntryCounts[Name];

            Result.Summary.PostProcessLocationBreakdown.Add(
                MoveTemp(Entry)
            );
        }
    }


    // --------------------------------------------------
    // Candidate buckets (deterministic, capped)
    // --------------------------------------------------

    auto BuildFilterBucket =
        [&](
            const TFunctionRef<
                bool(const FTAPostProcessSourceDetail&)>&
                Predicate,
            TArray<FTAPostProcessBucketEntry>& OutBucket,
            bool bAlphaOrder = true)
        {
            TArray<int32> Indices;

            Indices.Reserve(AllSources.Num());

            for (int32 Index = 0;
                 Index < AllSources.Num();
                 ++Index)
            {
                if (Predicate(AllSources[Index]))
                {
                    Indices.Add(Index);
                }
            }

            Indices.Sort(
                [&AllSources, bAlphaOrder](
                    int32 IndexA,
                    int32 IndexB)
                {
                    if (!bAlphaOrder)
                    {
                        // Caller-sorted buckets never reach here;
                        // the lambda below handles custom keys.
                    }

                    return SourceLess(
                        AllSources[IndexA],
                        AllSources[IndexB]
                    );
                }
            );

            CapBucket(
                Indices,
                Result.CandidateBucketsTruncated
            );

            OutBucket =
                IndicesToEntries(Indices, AllSources);
        };

    BuildFilterBucket(
        [](const FTAPostProcessSourceDetail& S)
        {
            return S.Unbound.bHasValue && S.Unbound.Value;
        },
        Result.CandidateBuckets.UnboundPostProcessVolumes
    );

    BuildFilterBucket(
        [](const FTAPostProcessSourceDetail& S)
        {
            return S.Unbound.bHasValue && !S.Unbound.Value;
        },
        Result.CandidateBuckets.BoundedPostProcessVolumes
    );

    // nonZeroPriorityVolumes: priority desc (deterministic
    // ordering only, NOT a performance ranking).
    {
        TArray<int32> Indices;

        for (int32 Index = 0;
             Index < AllSources.Num();
             ++Index)
        {
            const FTAPostProcessSourceDetail& S =
                AllSources[Index];

            if (S.SourceType == TEXT("PostProcessVolume") &&
                S.Priority.bHasValue &&
                S.Priority.Value != 0.0f)
            {
                Indices.Add(Index);
            }
        }

        Indices.Sort(
            [&AllSources](int32 IndexA, int32 IndexB)
            {
                const float PriorityA =
                    AllSources[IndexA].Priority.Value;

                const float PriorityB =
                    AllSources[IndexB].Priority.Value;

                if (PriorityA != PriorityB)
                {
                    return PriorityA > PriorityB;
                }

                return SourceLess(
                    AllSources[IndexA],
                    AllSources[IndexB]
                );
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.NonZeroPriorityVolumes =
            IndicesToEntries(Indices, AllSources);
    }

    BuildFilterBucket(
        [](const FTAPostProcessSourceDetail& S)
        {
            return S.SourceType == TEXT("PostProcessVolume") &&
                S.BlendWeight.bHasValue &&
                S.BlendWeight.Value != 1.0f;
        },
        Result.CandidateBuckets.NonDefaultBlendWeightVolumes
    );

    BuildFilterBucket(
        [](const FTAPostProcessSourceDetail& S)
        {
            return S.SourceType == TEXT("CameraComponent");
        },
        Result.CandidateBuckets.CameraPostProcessSources
    );

    BuildFilterBucket(
        [](const FTAPostProcessSourceDetail& S)
        {
            return S.SettingsFacts.OverrideCount > 0;
        },
        Result.CandidateBuckets.SourcesWithOverrides
    );

    // topByOverrideCount: overrideCount desc (deterministic
    // ordering only).
    {
        TArray<int32> Indices;

        Indices.Reserve(AllSources.Num());

        for (int32 Index = 0;
             Index < AllSources.Num();
             ++Index)
        {
            Indices.Add(Index);
        }

        Indices.Sort(
            [&AllSources](int32 IndexA, int32 IndexB)
            {
                const int32 CountA =
                    AllSources[IndexA]
                        .SettingsFacts.OverrideCount;

                const int32 CountB =
                    AllSources[IndexB]
                        .SettingsFacts.OverrideCount;

                if (CountA != CountB)
                {
                    return CountA > CountB;
                }

                return SourceLess(
                    AllSources[IndexA],
                    AllSources[IndexB]
                );
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.TopByOverrideCount =
            IndicesToEntries(Indices, AllSources);
    }

    BuildFilterBucket(
        [](const FTAPostProcessSourceDetail& S)
        {
            return S.WeightedBlendableCount > 0;
        },
        Result.CandidateBuckets.SourcesWithWeightedBlendables
    );

    BuildFilterBucket(
        [](const FTAPostProcessSourceDetail& S)
        {
            return S.PostProcessMaterialCount > 0;
        },
        Result.CandidateBuckets.PostProcessMaterialSources
    );

    // nonZeroWeightedBlendables: max abs(weight) desc
    // (deterministic ordering only).
    {
        TArray<int32> Indices;

        for (int32 Index = 0;
             Index < AllSources.Num();
             ++Index)
        {
            const FTAPostProcessSourceDetail& S =
                AllSources[Index];

            bool bHasNonZero = false;

            for (const FTAPostProcessBlendableEntry& Entry :
                 S.WeightedBlendables)
            {
                if (Entry.Weight != 0.0f)
                {
                    bHasNonZero = true;
                    break;
                }
            }

            if (bHasNonZero)
            {
                Indices.Add(Index);
            }
        }

        Indices.Sort(
            [&AllSources](int32 IndexA, int32 IndexB)
            {
                const float WeightA =
                    GetMaxAbsBlendableWeight(
                        AllSources[IndexA]
                    );

                const float WeightB =
                    GetMaxAbsBlendableWeight(
                        AllSources[IndexB]
                    );

                if (WeightA != WeightB)
                {
                    return WeightA > WeightB;
                }

                return SourceLess(
                    AllSources[IndexA],
                    AllSources[IndexB]
                );
            }
        );

        CapBucket(
            Indices,
            Result.CandidateBucketsTruncated
        );

        Result.CandidateBuckets.NonZeroWeightedBlendables =
            IndicesToEntries(Indices, AllSources);
    }


    // --------------------------------------------------
    // Details (sorted, capped) + truncation flags
    // --------------------------------------------------

    TArray<FTAPostProcessSourceDetail> SortedDetails =
        AllSources;

    SortedDetails.Sort(
        [](const FTAPostProcessSourceDetail& A,
           const FTAPostProcessSourceDetail& B)
        {
            return SourceLess(A, B);
        }
    );

    Result.SourceDetailsTruncated =
        SortedDetails.Num() > MaxPostProcessDetailsHardLimit;

    if (Result.SourceDetailsTruncated)
    {
        SortedDetails.SetNum(MaxPostProcessDetailsHardLimit);
    }

    Result.Sources.Details = MoveTemp(SortedDetails);


    // --------------------------------------------------
    // Success
    // --------------------------------------------------

    Result.bSuccess = true;

    Result.Message =
        FString::Printf(
            TEXT(
                "Scanned %d loaded-scene PostProcess "
                "configuration source(s); found %d source(s) "
                "with supported overrides."
            ),
            Result.Summary.SettingsSourceCount,
            Result.Summary.SettingsSourceWithOverridesCount
        );

    return Result;
}