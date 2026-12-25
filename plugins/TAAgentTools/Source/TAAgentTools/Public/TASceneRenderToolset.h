#pragma once

#include "CoreMinimal.h"
#include "ToolsetRegistry/ToolsetDefinition.h"
#include "TASceneRenderToolset.generated.h"


USTRUCT(BlueprintType)
struct FTARendererFeatureSummary
{
    GENERATED_BODY()

    // 当前运行时 CVar 原始值。
    // -1 表示没有找到该 CVar。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NaniteCVar = -1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 VirtualShadowMapsCVar = -1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 DynamicGIMethodCVar = -1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ReflectionMethodCVar = -1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bNaniteEnabled = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bVirtualShadowMapsEnabled = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bLumenGIConfigured = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bLumenReflectionsConfigured = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString DynamicGIMethod;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ReflectionMethod;
};


USTRUCT(BlueprintType)
struct FTASceneObjectSummary
{
    GENERATED_BODY()

    // 注意：这里只统计当前 Editor World 中“已加载”的 Actor。
    // World Partition 中未加载的 Actor 不包含在这里。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 LoadedActorCount = 0;

    // 普通 UStaticMeshComponent，不包括 ISM / HISM。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 RegularStaticMeshComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ISMComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 HISMComponentCount = 0;

    // UE 对象层记录的实例总数
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 LogicalInstanceCount = 0;

    // 当前 render-side instance buffer 中的实例总数
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 RenderInstanceCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 PCGProceduralISMComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 GPUProceduralInstanceCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 LightComponentCount = 0;

    // 这里只表示组件配置为 CastShadows，
    // 不等价于“当前帧一定产生了阴影 GPU 工作”。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ShadowCastingLightComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 PCGComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 GeneratedPCGComponentCount = 0;
};


USTRUCT(BlueprintType)
struct FTASceneRenderSummary
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString LevelPackage;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString WorldName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ViewportWidth = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ViewportHeight = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString RHI;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ShaderPlatform;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTARendererFeatureSummary Renderer;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTASceneObjectSummary Scene;
};

USTRUCT(BlueprintType)
struct FTALODTriangleInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 LODIndex = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TriangleCount = 0;
};


USTRUCT(BlueprintType)
struct FTAMaterialRenderInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SlotIndex = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString BlendMode;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bMasked = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bTwoSided = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bUsesWorldPositionOffset = false;
};


USTRUCT(BlueprintType)
struct FTAStaticMeshComponentRenderInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentClass;

    // StaticMesh / ISM / HISM
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentType;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Mobility;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bVisible = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bRegistered = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bCastShadow = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bNeverDistanceCull = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bGPUProceduralISM = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ProceduralInstanceCount = 0;

    // -----------------------------
    // Cull distance
    // -----------------------------

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    float MinDrawDistanceUU = 0.0f;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    float MinDrawDistanceMeters = 0.0f;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    float DesiredMaxDrawDistanceUU = 0.0f;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    float DesiredMaxDrawDistanceMeters = 0.0f;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    float CurrentMaxDrawDistanceUU = 0.0f;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    float CurrentMaxDrawDistanceMeters = 0.0f;


    // -----------------------------
    // World-space component bounds
    //
    // UE world units = centimeters.
    // Converted values are generated
    // here so the LLM does not need
    // to perform unit conversion.
    // -----------------------------

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsOriginUU = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsSizeUU = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsSizeMeters = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsSizeKilometers = FVector::ZeroVector;


    // -----------------------------
    // Static Mesh asset
    // -----------------------------

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 LODCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTALODTriangleInfo> LODs;

    // Asset configuration only.
    // Does not by itself prove that Nanite
    // rendered this component in this frame.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bNaniteConfigured = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bHasValidNaniteData = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NaniteTriangleCount = 0;

    // Component-side overrides
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bForceDisableNanite = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bDisallowNanite = false;


    // -----------------------------
    // ISM / HISM
    // -----------------------------

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 LogicalInstanceCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 RenderInstanceCount = 0;


    // -----------------------------
    // Materials
    // -----------------------------

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAMaterialRenderInfo> Materials;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bMaterialsTruncated = false;
};


USTRUCT(BlueprintType)
struct FTAActorRenderInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector LocationUU = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FRotator Rotation = FRotator::ZeroRotator;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector Scale = FVector::OneVector;


    // Actor aggregate bounds
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsOriginUU = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsSizeUU = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsSizeMeters = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsSizeKilometers = FVector::ZeroVector;


    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 StaticMeshComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAStaticMeshComponentRenderInfo> StaticMeshComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bMeshComponentsTruncated = false;
};


USTRUCT(BlueprintType)
struct FTASelectedActorRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Message;

    // Actual number selected in UE.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SelectedActorCount = 0;

    // We intentionally limit returned Actors
    // to avoid flooding the Agent context.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bActorsTruncated = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAActorRenderInfo> Actors;
};

// ------------------------------------------------------------------
// Nullable JSON value wrappers.
//
// These serialize as "number|null" / "integer|null" / "boolean|null"
// via FTAToolsetNullableNumberConverter (registered on module
// startup). null means "not available or not applicable" —
// the value is never guessed.
// ------------------------------------------------------------------

USTRUCT(BlueprintType)
struct FTANullableFloat32
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bHasValue = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    float Value = 0.0f;
};


USTRUCT(BlueprintType)
struct FTANullableInt32
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bHasValue = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 Value = 0;
};


USTRUCT(BlueprintType)
struct FTANullableBoolean
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bHasValue = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Value = false;
};


USTRUCT(BlueprintType)
struct FTAMaterialRenderContext
{
    GENERATED_BODY()

    // E.g. "SM6" — via GetFeatureLevelName(GMaxRHIFeatureLevel).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString FeatureLevel;

    // E.g. "PC D3D SM6" — the editor's active shader platform.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ShaderPlatform;

    // E.g. "High" — current scalability material quality level.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialQualityLevel;
};


USTRUCT(BlueprintType)
struct FTAMaterialTextureDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString TextureName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString TexturePath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString TextureClass;

    // Asset-level (source/import) pixel dimensions.
    // null when the texture is not a UTexture2D.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 Width;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 Height;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 NumMips;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString LODGroup;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool NeverStream = false;

    // null when the texture is not a UTexture2D.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean VirtualTextureStreaming;
};


USTRUCT(BlueprintType)
struct FTAMaterialDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SlotIndex = 0;

    // Static mesh asset slot name; "" when unavailable.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString SlotName;

    // Component-level override material (never the mesh asset default).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialClass;

    // Base UMaterial at the root of the instance chain.
    // Equal to the material itself when it is a plain UMaterial.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString BaseMaterialName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString BaseMaterialPath;

    // Ancestor material paths: immediate parent first, base UMaterial
    // last. Empty when the material is not a UMaterialInstance.
    // Max depth 16 (see MATERIAL_PARENT_DEPTH_LIMIT); cycle-safe.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> ParentChain;

    // UE enum string, e.g. "Surface", "Deferred Decal".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialDomain;

    // UE enum string, e.g. "Opaque", "Masked", "Translucent".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString BlendMode;

    // true when the effective BlendMode is BLEND_Masked.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Masked = false;

    // From the engine's official IsTranslucentBlendMode().
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Translucent = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool TwoSided = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool UsesWorldPositionOffset = false;

    // Opacity mask clip value for masked materials.
    // null when the material is not masked (not applicable) or the
    // value cannot be obtained reliably. Never guessed.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 OpacityMaskClipValue;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 UsedTextureCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAMaterialTextureDetail> UsedTextures;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool TexturesTruncated = false;
};


USTRUCT(BlueprintType)
struct FTAMeshComponentMaterialDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentClass;

    // "" when the component has no static mesh assigned.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshName;

    // Effective material slot count on the component
    // (component overrides included).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAMaterialDetail> Materials;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool MaterialsTruncated = false;
};


USTRUCT(BlueprintType)
struct FTAActorMaterialDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAMeshComponentMaterialDetail> MeshComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool ComponentsTruncated = false;
};


USTRUCT(BlueprintType)
struct FTAMaterialRenderSummary
{
    GENERATED_BODY()

    // Counts cover the reported (non-truncated) material entries.
    // "Unique" = deduplicated by material/texture path.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 UniqueMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 UniqueTextureCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaskedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TranslucentMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TwoSidedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 WpoMaterialCount = 0;
};


USTRUCT(BlueprintType)
struct FTAMaterialSemantics
{
    GENERATED_BODY()

    // Each string ends with "This alone does not prove ...".

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Masked;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString TwoSided;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString UsesWorldPositionOffset;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString TextureDimensions;
};


USTRUCT(BlueprintType)
struct FTAMaterialRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAMaterialRenderContext Context;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SelectedActorCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool ActorsTruncated = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAActorMaterialDetail> Actors;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAMaterialRenderSummary Summary;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAMaterialSemantics Semantics;

    // Non-fatal warning strings, e.g. "MATERIAL_NULL: ...".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> Warnings;
};


// ------------------------------------------------------------------
// Shadow render facts (GetShadowRenderSummary).
//
// This tool only collects deterministic scene facts:
// shadow-casting lights, shadow caster components and their
// configuration. It NEVER outputs performance verdicts
// (no bottleneck / expensive / GPU cost / severity).
// ------------------------------------------------------------------


USTRUCT(BlueprintType)
struct FTAShadowRenderContext
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString LevelPackage;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString WorldName;

    // r.Shadow.Virtual.Enable > 0 at query time.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool VirtualShadowMapsEnabled = false;

    // E.g. "SM6" — via GetFeatureLevelName(GMaxRHIFeatureLevel).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString FeatureLevel;

    // E.g. "PC D3D SM6" — the editor's active shader platform.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ShaderPlatform;
};


USTRUCT(BlueprintType)
struct FTAShadowedLightInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentClass;

    // "Directional" | "Point" | "Spot" | "Rect" | "Other".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString LightType;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Mobility;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Visible = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AffectsWorld = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CastShadows = false;

    // Always readable in UE 5.8; wrapped as nullable per schema.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean CastStaticShadows;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean CastDynamicShadows;

    // Total energy that the light emits.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 Intensity;

    // null for directional lights (not applicable).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 AttenuationRadiusUU;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 AttenuationRadiusMeters;

    // From ULightComponent; scales shadowmap resolution.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 ShadowResolutionScale;
};


USTRUCT(BlueprintType)
struct FTAShadowCasterMaterialFeatures
{
    GENERATED_BODY()

    // Aggregated over the component's material slots.
    // Named without the b-prefix so the JSON keys stay
    // "anyMasked" / "anyTwoSided" / "anyWPO" per schema.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaskedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TwoSidedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 WpoMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyMasked = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyTwoSided = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyWPO = false;
};


USTRUCT(BlueprintType)
struct FTAShadowCasterDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentClass;

    // "StaticMesh" | "ISM" | "HISM" | "PCGProceduralISM" | "SkeletalMesh".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentType;

    // "" when no mesh asset is assigned.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Mobility;

    // Caster gate: only CastShadow == true components are collected.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CastShadow = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean CastStaticShadow;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean CastDynamicShadow;

    // null when the component type has no instance data (e.g. SMC).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 LogicalInstanceCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 RenderInstanceCount;

    // PCGProceduralISM only; null otherwise.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 ProceduralInstanceCount;

    // Component world-space bounds (UE units = cm, converted here).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsSizeMeters = FVector::ZeroVector;

    // Asset configuration only (StaticMesh->IsNaniteEnabled()).
    // Does NOT prove that Nanite rendered this component.
    // null when not applicable (e.g. skeletal meshes).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean NaniteConfigured;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool HasValidNaniteData = false;

    // Component-side Nanite overrides.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool ForceDisableNanite = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool DisallowNanite = false;

    // Effective material slot count on the component.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAShadowCasterMaterialFeatures MaterialFeatures;
};


USTRUCT(BlueprintType)
struct FTAShadowCasterCandidates
{
    GENERATED_BODY()

    // Each bucket is capped at MaxCandidateBucketEntries.
    // A caster may legitimately appear in multiple buckets.
    // Bucket ordering is deterministic, NOT a performance ranking.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAShadowCasterDetail> TopByInstanceCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAShadowCasterDetail> TopByBoundsSize;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAShadowCasterDetail> WpoCasters;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAShadowCasterDetail> MaskedCasters;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAShadowCasterDetail> TwoSidedCasters;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAShadowCasterDetail> MovableCasters;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAShadowCasterDetail> NonNaniteCasters;
};


USTRUCT(BlueprintType)
struct FTAShadowRenderSummary
{
    GENERATED_BODY()

    // Counts only. Based on the FULL loaded-scene scan,
    // never on the truncated candidate buckets.
    // No field here is a performance verdict.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TotalLightCount = 0;

    // Lights configured with CastShadows && bAffectsWorld
    // (same口径 as GetSceneRenderSummary).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ShadowCastingLightCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ShadowCasterComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 StaticMeshCasterCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 IsmCasterCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 HismCasterCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 PcgProceduralCasterCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 StaticMobilityCasterCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 StationaryMobilityCasterCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MovableMobilityCasterCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NaniteConfiguredCasterCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NonNaniteConfiguredCasterCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaskedCasterCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TwoSidedCasterCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 WpoCasterCount = 0;

    // Casters that are BOTH masked and WPO.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaskedAndWpoCasterCount = 0;

    // Instance totals across shadow caster components only.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 TotalLogicalInstances = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 TotalRenderInstances = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 TotalProceduralInstances = 0;
};


USTRUCT(BlueprintType)
struct FTAShadowSemantics
{
    GENERATED_BODY()

    // Each string ends with "This alone does not prove ...".

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString WpoCaster;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaskedCaster;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString TwoSidedCaster;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString NonNaniteCaster;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Bounds;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString InstanceCount;
};


USTRUCT(BlueprintType)
struct FTAShadowRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAShadowRenderContext Context;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAShadowRenderSummary Summary;

    // Only lights with CastShadows == true are listed.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAShadowedLightInfo> ShadowedLights;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAShadowCasterCandidates CasterCandidates;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAShadowSemantics Semantics;

    // Non-fatal warning strings, e.g. "CASTER_QUERY_FAILED: ...".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> Warnings;

    // True when the total shadow caster count exceeded
    // MaxCasterDetailsHardLimit (32): the candidate buckets then
    // cannot represent every caster. Summary counts stay complete.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CasterDetailsTruncated = false;

    // True when any candidate bucket exceeded its entry cap
    // (20): some eligible candidates were dropped from that bucket.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CandidateBucketsTruncated = false;
};


// --------------------------------------------------------------
// GetFoliageRenderSummary() structs
// --------------------------------------------------------------


USTRUCT(BlueprintType)
struct FTASceneFoliageContext
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString LevelPackage;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString WorldName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool NaniteEnabled = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool VirtualShadowMapsEnabled = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString FeatureLevel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ShaderPlatform;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageCulling
{
    GENERATED_BODY()

    // ISM-family / PCGProceduralISM only via GetCullDistances();
    // null for other component types (no such API).

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 StartCullDistanceUU;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 StartCullDistanceMeters;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 EndCullDistanceUU;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 EndCullDistanceMeters;

    // LDMaxDrawDistance ("Desired Max Draw Distance"),
    // exists on every primitive.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    float MaxDrawDistanceUU = 0.0f;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    float MaxDrawDistanceMeters = 0.0f;

    // CachedMaxDrawDistance; 0 indicates the primitive
    // should not be culled by distance.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    float CachedMaxDrawDistanceUU = 0.0f;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    float CachedMaxDrawDistanceMeters = 0.0f;

    // EndCullDistance > 0 ("0 disables"). null when the component
    // type exposes no start/end cull distance API.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean FiniteEndCullDistance;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageLODInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 LodIndex = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 TriangleCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 VertexCount;

    // FPerPlatformFloat::Default of RenderData->ScreenSize[LOD].
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 ScreenSize;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageLOD
{
    GENERATED_BODY()

    // Asset configuration only. null when no mesh asset is assigned.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 LodCount;

    // UStaticMeshComponent::ForcedLodModel.
    // "If 0, auto-select LOD level. If > 0, force to (ForcedLodModel-1)".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ForcedLOD = 0;

    // UStaticMeshComponent::MinLOD ("smallest LOD that will be used",
    // ignored when ForcedLOD is enabled).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MinLOD = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTASceneFoliageLODInfo> Lods;

    // Intentionally always null: this tool does not read
    // current-frame LOD state.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 CurrentFrameLOD;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageMaterialInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SlotIndex = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialName;

    // "Opaque" | "Masked" | "Translucent" | ... (GetBlendModeString).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString BlendMode;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Masked = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool TwoSided = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool UsesWorldPositionOffset = false;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageMaterialFeatures
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaskedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TwoSidedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 WpoMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyMasked = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyTwoSided = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyWPO = false;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageComponent
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentClass;

    // "LandscapeGrass" | "Foliage" | "PCGProceduralISM"
    // (class-based detection, no name-string heuristics).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString SourceCategory;

    // "ISM" | "HISM" | "Other" (e.g. PCGProceduralISM derives
    // from UStaticMeshComponent, not from the ISM family).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString InstanceComponentType;

    // "" when no mesh asset is assigned.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Mobility;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Visible = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Registered = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CastShadow = false;

    // null when the component type has no such instance data.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 LogicalInstanceCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 RenderInstanceCount;

    // PCGProceduralISM only; null otherwise.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 ProceduralInstanceCount;

    // Component world-space bounds (UE units = cm, converted here).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsSizeMeters = FVector::ZeroVector;

    // Asset configuration only (StaticMesh->IsNaniteEnabled()).
    // Does NOT prove that Nanite rendered this component.
    // null when no mesh asset is assigned.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean NaniteConfigured;

    // null when no mesh asset is assigned.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean HasValidNaniteData;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTASceneFoliageCulling Culling;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTASceneFoliageLOD Lod;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTASceneFoliageMaterialInfo> Materials;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTASceneFoliageMaterialFeatures MaterialFeatures;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageBucketEntry
{
    GENERATED_BODY()

    // Compressed bucket entry: caster detail lives in
    // components.details; buckets keep only the fields needed
    // for the bucket's own focus plus identity.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentClass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString SourceCategory;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString InstanceComponentType;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Mobility;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CastShadow = false;

    // Display-ordering value only, NOT a performance ranking.
    // Source: "procedural" | "render" | "logical" | "none".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 InstanceRankingValue = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString InstanceRankingSource;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean NaniteConfigured;

    // LOD 0 triangle count of the mesh asset (never multiplied
    // by instance count). null when unavailable.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 Lod0TriangleCount;

    // null when the component type exposes no start/end
    // cull distance API.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean FiniteEndCullDistance;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 EndCullDistanceMeters;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTASceneFoliageMaterialFeatures MaterialFeatures;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageCandidateBuckets
{
    GENERATED_BODY()

    // Each bucket is capped at MaxFoliageBucketEntries (20).
    // A component may legitimately appear in multiple buckets.
    // Bucket ordering is deterministic, NOT a performance ranking.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTASceneFoliageBucketEntry> TopByInstanceCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTASceneFoliageBucketEntry> TopByLOD0TriangleCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTASceneFoliageBucketEntry> MaskedComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTASceneFoliageBucketEntry> TwoSidedComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTASceneFoliageBucketEntry> WpoComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTASceneFoliageBucketEntry> MaskedTwoSidedWpoComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTASceneFoliageBucketEntry> ShadowCasters;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTASceneFoliageBucketEntry> NonNaniteComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTASceneFoliageBucketEntry> NoFiniteCullDistance;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageSummary
{
    GENERATED_BODY()

    // All 19 counters below are based on the FULL loaded-scene scan,
    // never on truncated buckets.

    // Categorized components (LandscapeGrass + Foliage + PCG).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 FoliageComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 LandscapeGrassComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 FoliageInstancedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 PcgProceduralIsmComponentCount = 0;

    // Categorized components by instance component type:
    // ISM / HISM / Other (e.g. PCGProceduralISM). Their sum
    // equals foliageComponentCount.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 IsmComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 HismComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 OtherInstanceComponentCount = 0;

    // ISM-family components OUTSIDE the three foliage categories.
    // Background scan fact only; NOT part of the foliage
    // population (not in foliageComponentCount nor in
    // ISM / HISM / Other above).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 UncategorizedISMFamilyComponentCount = 0;

    // Unique mesh asset path among categorized components.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 UniqueMeshCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 TotalLogicalInstances = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 TotalRenderInstances = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 TotalProceduralInstances = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ShadowCastingComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NaniteConfiguredComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NonNaniteConfiguredComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaskedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TwoSidedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 WpoComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaskedTwoSidedWpoComponentCount = 0;

    // Counted only when FiniteEndCullDistance is confirmed
    // (null components are excluded from both counters).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ComponentsWithFiniteCullDistance = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ComponentsWithoutFiniteCullDistance = 0;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageSemantics
{
    GENERATED_BODY()

    // Each string ends with what the value does NOT prove.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString InstanceCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString NaniteConfigured;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString CullDistance;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Lod;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialFeatures;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Bounds;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString InstanceRanking;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Buckets;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageComponents
{
    GENERATED_BODY()

    // Full details for every categorized component, sorted by
    // (actorLabel, componentName), capped at
    // MaxFoliageDetailsHardLimit. Summary counts stay complete.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTASceneFoliageComponent> Details;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTASceneFoliageContext Context;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTASceneFoliageSummary Summary;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTASceneFoliageComponents Components;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTASceneFoliageCandidateBuckets CandidateBuckets;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTASceneFoliageSemantics Semantics;

    // Non-fatal warning strings, e.g.
    // "FOLIAGE_CULL_QUERY_FAILED: ...".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> Warnings;

    // Total categorized components found by the full scan.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ComponentsScanned = 0;

    // True when the categorized component count exceeded
    // MaxFoliageDetailsHardLimit (32): components.details
    // cannot represent every component. Summary counts stay
    // complete.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool ComponentDetailsTruncated = false;

    // True when any candidate bucket exceeded its entry cap
    // (20): some eligible components were dropped from that
    // bucket.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CandidateBucketsTruncated = false;
};


// --------------------------------------------------------------
// GetBasePassRenderSummary() structs
// --------------------------------------------------------------
//
// This tool collects deterministic loaded-scene BasePass-relevant
// configuration candidates. It does NOT read current-frame BasePass
// participants and contains NO RenderDoc facts. No field here is a
// performance verdict.
// --------------------------------------------------------------


USTRUCT(BlueprintType)
struct FTABasePassRenderContext
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString LevelPackage;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString WorldName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool NaniteEnabled = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool VirtualShadowMapsEnabled = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString FeatureLevel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ShaderPlatform;
};


USTRUCT(BlueprintType)
struct FTABasePassRelevance
{
    GENERATED_BODY()

    // Loaded-scene configuration gate:
    // registered && visible && bRenderInMainPass != false &&
    // at least one Surface Opaque/Masked material slot.
    // Does NOT prove the component actually rendered in
    // BasePass at capture time.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool ConfiguredMainPassCandidate = false;

    // null only when the component itself is invalid
    // (otherwise the bit is always readable).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean RenderInMainPass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool HasSurfaceOpaqueMaterial = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool HasSurfaceMaskedMaterial = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool HasSurfaceOpaqueOrMaskedMaterial = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool HasTranslucentMaterial = false;

    // Deterministic human-readable gate explanation, e.g.
    // "not registered", "bRenderInMainPass is false",
    // "no surface opaque or masked material slot".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> Basis;
};


USTRUCT(BlueprintType)
struct FTABasePassMaterialInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SlotIndex = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialName;

    // Base UMaterial's MaterialDomain property (via GetMaterial()),
    // raw enum name (e.g. "MD_Surface") — same口径 as
    // GetMaterialRenderInfo(). "" when the base material cannot
    // be resolved; never guessed.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialDomain;

    // "Opaque" | "Masked" | "Translucent" | ...
    // (shared TAMaterialPrivate::GetBlendModeString).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString BlendMode;

    // BlendMode == BLEND_Masked exactly (shared
    // TAMaterialPrivate口径; not UMaterial::IsMasked()).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Masked = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool TwoSided = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool UsesWorldPositionOffset = false;

    // GetShadingModels().HasShadingModel(MSM_SingleLayerWater).
    // null when the material cannot be queried.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean HasSingleLayerWaterShadingModel;
};


USTRUCT(BlueprintType)
struct FTABasePassMaterialFeatures
{
    GENERATED_BODY()

    // Aggregated over the component's material slots.
    // Named without the b-prefix so the JSON keys stay
    // "anyOpaque" / "anyMasked" / ... per schema.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SurfaceMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 OpaqueMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaskedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TranslucentMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TwoSidedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 WpoMaterialCount = 0;

    // At least one slot is Surface (MD_Surface) with
    // Opaque blend mode.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyOpaque = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyMasked = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyTranslucent = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyTwoSided = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyWPO = false;

    // At least one slot is Surface (MD_Surface) with Opaque or
    // Masked blend mode.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyOpaqueOrMaskedSurface = false;

    // null when no material slot could be queried at all.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean AnySingleLayerWater;
};


USTRUCT(BlueprintType)
struct FTABasePassComponentDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentClass;

    // "LandscapeGrass" | "Foliage" | "PCGProceduralISM" |
    // "HISM" | "ISM" | "SkeletalMesh" | "StaticMesh" |
    // "OtherMesh". Most-derived class, mutually exclusive,
    // class checks only (never name-string heuristics).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentCategory;

    // "" when the mesh type has no mesh asset assigned.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Mobility;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Registered = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Visible = false;

    // USceneComponent::bHiddenInGame configuration bit.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool HiddenInGame = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CastShadow = false;

    // UPrimitiveComponent::bRenderInDepthPass configuration bit.
    // A configuration fact only: does NOT prove current-frame
    // PrePass or depth-pass draw submission. null only when the
    // component itself is invalid (otherwise always readable).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean RenderInDepthPass;

    // null when the component type has no such instance data.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 LogicalInstanceCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 RenderInstanceCount;

    // PCGProceduralISM only; null otherwise.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 ProceduralInstanceCount;

    // Component world-space bounds (UE units = cm, converted here).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsSizeMeters = FVector::ZeroVector;

    // Asset configuration only. null when the component has no
    // Nanite-capable semantics (skeletal / other mesh / no mesh
    // asset): null is unknown, NOT "non-Nanite".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean NaniteConfigured;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean HasValidNaniteData;

    // Asset LOD 0 triangle count (StaticMesh->GetNumTriangles(0)),
    // same口径 as the foliage tool's LOD facts. null when no
    // static mesh asset or no render data.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 Lod0TriangleCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTABasePassRelevance BasePassRelevance;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassMaterialInfo> Materials;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTABasePassMaterialFeatures MaterialFeatures;
};


USTRUCT(BlueprintType)
struct FTABasePassBucketEntry
{
    GENERATED_BODY()

    // Compressed bucket entry: full detail lives in details;
    // buckets keep only the 20 whitelisted fields below.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentClass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentCategory;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Mobility;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Visible = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Registered = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CastShadow = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean RenderInMainPass;

    // UPrimitiveComponent::bRenderInDepthPass configuration bit
    // (same semantics as the detail field).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean RenderInDepthPass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean NaniteConfigured;

    // Asset HasValidNaniteData() fact; null when no Nanite-capable
    // semantics (mirrors the detail field).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean HasValidNaniteData;

    // Display-ordering value only, NOT a performance ranking.
    // Source: "procedural" | "render" | "logical" | "none".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 InstanceRankingValue = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString InstanceRankingSource;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 Lod0TriangleCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsSizeMeters = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTABasePassMaterialFeatures MaterialFeatures;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTABasePassRelevance BasePassRelevance;
};


USTRUCT(BlueprintType)
struct FTABasePassCandidateBuckets
{
    GENERATED_BODY()

    // Each bucket is capped at MaxBasePassBucketEntries (20).
    // A component may legitimately appear in multiple buckets.
    // Bucket ordering is deterministic, NOT a performance ranking.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> TopByInstanceCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> TopByLOD0TriangleCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> TopByBoundsSize;

    // Material-slot structural ordering only (slot count desc),
    // NOT a shader cost ranking.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> TopByMaterialSlotCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> ConfiguredMainPassCandidates;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> MaskedComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> TwoSidedComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> WpoComponents;

    // anyMasked && anyTwoSided && anyWPO. Configuration
    // population sample only: does not imply high overdraw,
    // high vertex cost, or high GPU cost.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> MaskedTwoSidedWpoComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> TranslucentComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> OpaqueComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> MixedOpaqueMaskedComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> NaniteComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> NonNaniteComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> RenderInMainPassFalseComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassBucketEntry> SingleLayerWaterComponents;
};


USTRUCT(BlueprintType)
struct FTABasePassRenderSummary
{
    GENERATED_BODY()

    // All 37 counters below are based on the FULL loaded-scene
    // scan, never on the truncated buckets or details.
    // The three instance families are never summed.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MeshComponentCount = 0;

    // Mutually exclusive categories; their sum equals
    // meshComponentCount.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 LandscapeGrassComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 FoliageComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 PcgProceduralIsmComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 HismComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 IsmComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SkeletalMeshComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 StaticMeshComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 OtherMeshComponentCount = 0;

    // Tri-state Nanite facts. Components without Nanite-capable
    // semantics (skeletal / other mesh / no mesh asset) count as
    // naniteUnknown, NOT as non-Nanite. Sum of the three equals
    // meshComponentCount.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NaniteConfiguredComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NonNaniteConfiguredComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NaniteUnknownComponentCount = 0;

    // IsVisible() / IsRegistered() loaded-scene facts.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 VisibleComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NotVisibleComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 RegisteredComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 UnregisteredComponentCount = 0;

    // bRenderInMainPass tri-state (unknown = component invalid).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 RenderInMainPassTrueCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 RenderInMainPassFalseCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 RenderInMainPassUnknownCount = 0;

    // bRenderInDepthPass tri-state (unknown = component invalid).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 RenderInDepthPassTrueCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 RenderInDepthPassFalseCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 RenderInDepthPassUnknownCount = 0;

    // Passed the full loaded-scene BasePass configuration gate.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ConfiguredMainPassCandidateCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SurfaceOpaqueOrMaskedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 OpaqueComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaskedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TwoSidedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 WpoComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MixedOpaqueMaskedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SingleLayerWaterComponentCount = 0;

    // Unique resolved mesh asset identities in the full scan
    // (deduplicated by stable asset path; null meshes are not
    // included).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 UniqueMeshCount = 0;

    // Unique assigned UMaterialInterface identities across all
    // resolved material slots of the full scan (deduplicated by
    // stable asset path, never by display name; unresolvable
    // materials are not included).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 UniqueMaterialCount = 0;

    // castShadow == true component count in the full scan.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ShadowCastingComponentCount = 0;

    // Instance totals across ALL mesh components. The three
    // families measure different things and are never summed.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 TotalLogicalInstances = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 TotalRenderInstances = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 TotalProceduralInstances = 0;
};


USTRUCT(BlueprintType)
struct FTABasePassSemantics
{
    GENERATED_BODY()

    // Each string ends with what the value does NOT prove.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentCategory;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ConfiguredMainPassCandidate;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString RenderInMainPass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString RenderInDepthPass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString CurrentFrameVisibility;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Material;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Lod;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Lod0Triangles;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString InstanceCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString NaniteConfigured;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialDomain;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString BlendMode;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Masked;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString TwoSided;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString WorldPositionOffset;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString SingleLayerWater;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Bounds;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Buckets;
};


USTRUCT(BlueprintType)
struct FTABasePassRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SchemaVersion = 2;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTABasePassRenderContext Context;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTABasePassRenderSummary Summary;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTABasePassCandidateBuckets CandidateBuckets;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTABasePassSemantics Semantics;

    // Non-fatal warning strings, e.g.
    // "BASEPASS_MESH_QUERY_FAILED: ...".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> Warnings;

    // Sorted by (actorLabel, componentName, actorClass),
    // capped at MaxBasePassDetailsHardLimit. Summary counts
    // stay complete.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTABasePassComponentDetail> Details;

    // Total UMeshComponent instances found by the full scan.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ComponentsScanned = 0;

    // True when the component count exceeded
    // MaxBasePassDetailsHardLimit (32): details cannot
    // represent every component. Summary counts stay complete.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool ComponentDetailsTruncated = false;

    // True when any candidate bucket exceeded its entry cap
    // (20): some eligible components were dropped from that
    // bucket.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CandidateBucketsTruncated = false;
};


// --------------------------------------------------------------
// GetTranslucencyRenderSummary() structs.
//
// Loaded-scene translucency configuration facts only:
// Surface-domain translucent materials and other reliably
// identifiable translucent rendering configuration.
// No RenderDoc facts, no current-frame draw lists, no timing,
// no overdraw/refraction verdicts.
// --------------------------------------------------------------

USTRUCT(BlueprintType)
struct FTATranslucencyRenderContext
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString LevelPackage;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString WorldName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool NaniteEnabled = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool VirtualShadowMapsEnabled = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString FeatureLevel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ShaderPlatform;
};


USTRUCT(BlueprintType)
struct FTATranslucencyMaterialInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SlotIndex = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialName;

    // Base UMaterial's MaterialDomain property, raw enum name
    // (e.g. "MD_Surface") — same口径 as GetMaterialRenderInfo()
    // and the BasePass tool. "" when unresolvable; never guessed.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialDomain;

    // Value-based domain check result (enum comparison, never a
    // localized-string comparison).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool IsSurface = false;

    // "Opaque" | "Masked" | "Translucent" | "Additive" | ...
    // (shared TAMaterialPrivate::GetBlendModeString).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString BlendMode;

    // UE IsTranslucentBlendMode() of the slot's effective blend
    // mode (translucent family, not only BLEND_Translucent).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool IsTranslucentBlendMode = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool TwoSided = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool UsesWorldPositionOffset = false;

    // GetShadingModels().HasShadingModel(MSM_SingleLayerWater).
    // null when the material cannot be queried. SingleLayerWater
    // does NOT by itself make a slot translucent.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean HasSingleLayerWaterShadingModel;

    // Base UMaterial's TranslucencyPass property, raw enum name
    // (e.g. "MTP_BeforeDOF"). "" when the base material cannot
    // be resolved. Only meaningful for translucent slots.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString TranslucencyPass;

    // Base UMaterial's bDisableDepthTest bit. null when the base
    // material cannot be resolved. Configuration fact only.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean DisableDepthTest;
};


USTRUCT(BlueprintType)
struct FTATranslucencyMaterialFeatures
{
    GENERATED_BODY()

    // Aggregated over the component's enumerated material slots.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SurfaceMaterialCount = 0;

    // Surface domain + IsTranslucentBlendMode == true.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SurfaceTranslucentMaterialCount = 0;

    // Surface domain + Opaque or Masked blend mode.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SurfaceOpaqueOrMaskedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnySurfaceTranslucent = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyOpaqueOrMaskedSurface = false;

    // TwoSided / WPO of the TRANSLUCENT SLOT itself, never an
    // opaque slot of the same component.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyTwoSidedTranslucent = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyWPOTranslucent = false;

    // null when no material slot could be queried at all.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean AnySingleLayerWater;

    // null when no translucent slot could be queried at all;
    // otherwise true iff a translucent slot has bDisableDepthTest.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean AnyDisableDepthTestTranslucent;

    // Exact blend-mode strings of translucent-family slots
    // (deduplicated, deterministic order).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> TranslucentBlendModes;

    // Resolved translucency-pass raw enum names of translucent
    // slots (deduplicated, deterministic order).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> TranslucencyPasses;

    // Exact UE blend-mode-enum flags for translucent-family
    // slots (enum comparison only, never material names).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyAdditive = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyModulate = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyAlphaComposite = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool AnyAlphaHoldout = false;
};


USTRUCT(BlueprintType)
struct FTATranslucencyRelevance
{
    GENERATED_BODY()

    // Loaded-scene configuration gate:
    // registered && visible &&
    // at least one Surface translucent material slot.
    // renderInMainPass is NOT part of the gate (kept as a
    // separate configuration fact). null only when the
    // registered/visible semantics are unavailable for the
    // component class.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean ConfiguredTranslucencyCandidate;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool HasSurfaceTranslucentMaterial = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool HasSurfaceOpaqueOrMaskedMaterial = false;

    // Surface translucent slots and NO Surface opaque/masked
    // slots.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool IsTranslucentOnly = false;

    // Both Surface translucent and Surface opaque/masked slots.
    // Does NOT mean one draw belongs to two passes.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool IsMixedSurface = false;

    // Deterministic human-readable gate explanation.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> Basis;
};


USTRUCT(BlueprintType)
struct FTATranslucencyLodInfo
{
    GENERATED_BODY()

    // Asset LOD 0 triangle count (same口径 as the BasePass
    // tool). null when no static mesh asset or no render data.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 Lod0TriangleCount;

    // StaticMesh->GetNumLODs(). null for non-static-mesh.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 LodCount;

    // UStaticMeshComponent::ForcedLodModel (0 = auto-select).
    // null for non-static-mesh components.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 ForcedLod;

    // UStaticMeshComponent::MinLOD. null for non-static-mesh.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 MinLod;

    // Always null: current-frame selected LOD is NOT measured.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 CurrentFrameLod;
};


USTRUCT(BlueprintType)
struct FTATranslucencyComponentDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentClass;

    // "LandscapeGrass" | "Foliage" | "PCGProceduralISM" |
    // "HISM" | "ISM" | "SkeletalMesh" | "StaticMesh" |
    // "Niagara" | "OtherPrimitive". Most-derived, mutually
    // exclusive, class checks only.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentCategory;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Registered = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Visible = false;

    // USceneComponent::bHiddenInGame. null when unavailable.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean HiddenInGame;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean RenderInMainPass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean RenderInDepthPass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CastShadow = false;

    // UPrimitiveComponent::TranslucencySortPriority. Ordering
    // configuration fact, NOT a GPU-cost score.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 TranslucencySortPriority;

    // "" when the component has no mesh asset / no mesh family.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshPath;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Mobility;

    // null when the component type has no such instance data.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 LogicalInstanceCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 RenderInstanceCount;

    // PCGProceduralISM only; null otherwise.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 ProceduralInstanceCount;

    // Display-ordering value only (procedural -> render ->
    // logical precedence, first non-null). NOT a performance
    // ranking.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 InstanceRankingValue = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString InstanceRankingSource;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsSizeMeters = FVector::ZeroVector;

    // Asset configuration only; null = unknown (no Nanite-
    // capable semantics), NOT "non-Nanite".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean NaniteConfigured;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean HasValidNaniteData;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTATranslucencyLodInfo Lod;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyMaterialInfo> Materials;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTATranslucencyMaterialFeatures MaterialFeatures;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTATranslucencyRelevance TranslucencyRelevance;
};


USTRUCT(BlueprintType)
struct FTATranslucencyBucketEntry
{
    GENERATED_BODY()

    // Compressed bucket entry: full detail lives in details.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentCategory;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MeshName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Visible = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Registered = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CastShadow = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 TranslucencySortPriority;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 InstanceRankingValue = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString InstanceRankingSource;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FVector BoundsSizeMeters = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean NaniteConfigured;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 Lod0TriangleCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTATranslucencyMaterialFeatures MaterialFeatures;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean ConfiguredTranslucencyCandidate;
};


USTRUCT(BlueprintType)
struct FTATranslucencyCandidateBuckets
{
    GENERATED_BODY()

    // Each bucket is capped at 20 entries. A component may
    // appear in multiple buckets. Bucket ordering is
    // deterministic, NOT a performance ranking.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> TopByInstanceCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> TopByLOD0TriangleCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> TopByBoundsSize;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> TopByMaterialSlotCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> ConfiguredTranslucencyCandidates;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> TranslucentOnlyComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> MixedOpaqueOrMaskedAndTranslucentComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> TwoSidedTranslucentComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> WpoTranslucentComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> ShadowCastingTranslucentComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> NonZeroTranslucencySortPriorityComponents;

    // Exact blend-mode buckets (IsTranslucentBlendMode family).
    // Classification uses the actual UE blend mode enum only,
    // never material names.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> AdditiveComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> ModulateComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> AlphaCompositeComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> AlphaHoldoutComponents;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBucketEntry> DisableDepthTestTranslucentComponents;
};


USTRUCT(BlueprintType)
struct FTATranslucencyBreakdownEntry
{
    GENERATED_BODY()

    // Generic breakdown row used for both blendModeBreakdown
    // (Name = blend-mode string) and translucencyPassBreakdown
    // (Name = translucency-pass raw enum name).

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Name;

    // Number of components with at least one material of this
    // blend mode / pass (a component counts once per mode).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ComponentCount = 0;

    // Number of material SLOTS of this blend mode / pass.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaterialSlotCount = 0;
};


USTRUCT(BlueprintType)
struct FTATranslucencyRejectionBreakdown
{
    GENERATED_BODY()

    // Counted over the FULL scan. Reasons overlap by design
    // (e.g. a component can be both not visible and have no
    // Surface translucent material); never summed.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NotRegistered = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NotVisible = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NoSurfaceTranslucentMaterial = 0;
};


USTRUCT(BlueprintType)
struct FTATranslucencyCoverage
{
    GENERATED_BODY()

    // "loaded_scene_UPrimitiveComponent".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString PrimitiveScanScope;

    // "verified" | "partial".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialCoverageStatus;

    // "verified" | "partial" (partial when Niagara
    // renderer-level material coverage is unresolved).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString NiagaraMaterialCoverageStatus;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> Notes;
};


USTRUCT(BlueprintType)
struct FTATranslucencyRenderSummary
{
    GENERATED_BODY()

    // All counters below are based on the FULL loaded-scene
    // scan, never on the truncated buckets or details.

    // Loaded-scene UPrimitiveComponents actually examined. This
    // includes non-renderable helper primitives (Box, Capsule,
    // collision, billboard, arrow, ...): it is NOT a renderable-
    // primitive population.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ScannedPrimitiveComponentCount = 0;

    // Scanned primitives with at least one valid enumerated
    // material.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MaterialBearingPrimitiveCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ConfiguredTranslucencyCandidateCount = 0;

    // Mutually exclusive categories; their sum equals
    // scannedRenderablePrimitiveCount.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 StaticMeshComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 IsmComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 HismComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 FoliageComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 LandscapeGrassComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 PcgProceduralISMComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SkeletalMeshComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NiagaraComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 OtherPrimitiveComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SurfaceTranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TranslucentOnlyComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 MixedOpaqueOrMaskedAndTranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TwoSidedTranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 WpoTranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ShadowCastingTranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SingleLayerWaterComponentCount = 0;

    // Total Surface + IsTranslucentBlendMode material slots in
    // the full scan.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SurfaceTranslucentMaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NonZeroTranslucencySortPriorityComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 DisableDepthTestTranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 UniqueMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 UniqueMeshCount = 0;

    // The three instance families are never summed.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 TotalLogicalInstances = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 TotalRenderInstances = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int64 TotalProceduralInstances = 0;

    // Scope label for BlendModeBreakdown:
    // "all_resolved_material_slots_all_domains".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString BlendModeBreakdownScope;

    // Sorted deterministically by Name.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBreakdownEntry> BlendModeBreakdown;

    // Surface (MD_Surface) + IsTranslucentBlendMode slots only,
    // by actual UE blend mode. Sorted deterministically by Name.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBreakdownEntry>
        SurfaceTranslucentBlendModeBreakdown;

    // Scope label for TranslucencyPassBreakdown:
    // "surface_translucent_material_slots".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString TranslucencyPassBreakdownScope;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyBreakdownEntry> TranslucencyPassBreakdown;

    // Surface translucent slots whose base UMaterial could not
    // be resolved (translucency pass unknown). Invariant:
    // known pass slots + unknown slots ==
    // surfaceTranslucentMaterialSlotCount.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TranslucencyPassUnknownMaterialSlotCount = 0;

    // Rejection reasons can overlap: do not sum the three into a
    // population count.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTATranslucencyRejectionBreakdown
        TranslucencyCandidateRejectionBreakdown;
};


USTRUCT(BlueprintType)
struct FTATranslucencySemantics
{
    GENERATED_BODY()

    // Each string ends with what the value does NOT prove.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString TranslucencyCandidate;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString CurrentFrameVisibility;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Material;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString BlendMode;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString TwoSided;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Wpo;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString SortPriority;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Lod;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Lod0Triangles;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString InstanceCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Bounds;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Nanite;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString SingleLayerWater;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Bucket;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString PrimitiveScanScope;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialBearingPopulation;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString BlendModeBreakdown;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString SurfaceTranslucentBlendModeBreakdown;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString TranslucencyPassBreakdown;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Coverage;
};


USTRUCT(BlueprintType)
struct FTATranslucencyComponents
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTATranslucencyComponentDetail> Details;
};


USTRUCT(BlueprintType)
struct FTATranslucencyRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SchemaVersion = 2;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTATranslucencyRenderContext Context;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTATranslucencyRenderSummary Summary;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTATranslucencyCoverage Coverage;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTATranslucencyComponents Components;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTATranslucencyCandidateBuckets CandidateBuckets;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTATranslucencySemantics Semantics;

    // Non-fatal warning strings, e.g.
    // "TRANSLUCENCY_MESH_QUERY_FAILED: ...".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> Warnings;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 ComponentsScanned = 0;

    // True when the scanned component count exceeded the
    // details hard cap (32). Summary counts stay complete.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool ComponentDetailsTruncated = false;

    // True when any candidate bucket exceeded its entry cap
    // (20).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CandidateBucketsTruncated = false;
};


// --------------------------------------------------------------
// GetPostProcessRenderSummary() structs.
//
// Loaded-scene PostProcess configuration facts only:
// APostProcessVolume sources, loaded UCameraComponent
// PostProcessSettings, WeightedBlendables and MD_PostProcess
// material facts. No RenderDoc facts, no current-frame pass
// action lists, no timing, no bottleneck verdicts.
// --------------------------------------------------------------

USTRUCT(BlueprintType)
struct FTAPostProcessRenderContext
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString LevelPackage;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString WorldName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString FeatureLevel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ShaderPlatform;
};


USTRUCT(BlueprintType)
struct FTAPostProcessCoverage
{
    GENERATED_BODY()

    // "verified" | "partial" | "verified_configuration".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString VolumeCoverageStatus;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString CameraPostProcessCoverageStatus;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString WeightedBlendableCoverageStatus;

    // Always false until a deterministic shared capture-camera
    // identity exists. Never guessed from the selected camera /
    // first camera actor / PlayerCameraManager.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CurrentCaptureCameraKnown = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> Notes;
};


USTRUCT(BlueprintType)
struct FTAPostProcessOverrideEntry
{
    GENERATED_BODY()

    // Whitelisted FPostProcessSettings field name (e.g.
    // "BloomIntensity"). Only entries whose bOverride_* bit is
    // set are listed.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Name;

    // Serialized value (float / enum raw name / vector string).
    // Configuration fact, never a cost value.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Value;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Category;
};


USTRUCT(BlueprintType)
struct FTAPostProcessSettingsFacts
{
    GENERATED_BODY()

    // Number of whitelisted fields with bOverride_* == true in
    // this source. NOT an effect count, pass count or GPU-cost
    // score.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 OverrideCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessOverrideEntry> Overrides;

    // Deduplicated category names, deterministic order.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> OverrideCategories;
};


USTRUCT(BlueprintType)
struct FTAPostProcessBlendableEntry
{
    GENERATED_BODY()

    // Blend weight configuration fact; not GPU cost / pixel
    // coverage / shader complexity.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    float Weight = 0.0f;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ObjectName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ObjectClass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool IsMaterialInterface = false;

    // "" when the object is not a material interface.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialPath;

    // Raw enum name (e.g. "MD_PostProcess"); "" when not a
    // material or unresolvable. Never guessed.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString MaterialDomain;

    // null when the object is not a material interface.
    // MD_PostProcess == true only via the enum value, never via
    // the material name.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean IsPostProcessMaterial;

    // Raw EBlendableLocation enum name (e.g.
    // "BL_SceneColorAfterDOF"); "" when not a material or
    // unresolvable.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString PostProcessLocation;

    // Material blendable priority (verified UE 5.8.1
    // UMaterialInterface::GetBlendablePriority); null when not a
    // material.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableInt32 BlendablePriority;
};


USTRUCT(BlueprintType)
struct FTAPostProcessSourceDetail
{
    GENERATED_BODY()

    // "PostProcessVolume" | "CameraComponent" |
    // "OtherPostProcessSource".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString SourceType;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorClass;

    // "" for volume sources (no component identity).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentClass;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Enabled = false;

    // null for camera sources (volume-specific fact).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean Unbound;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 Priority;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 BlendRadius;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 BlendWeight;

    // null for volume sources (camera-specific fact).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 CameraPostProcessBlendWeight;

    // Always "unknown" without a deterministic capture-camera
    // identity.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString CurrentCaptureApplicability;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAPostProcessSettingsFacts SettingsFacts;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBlendableEntry> WeightedBlendables;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 WeightedBlendableCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 PostProcessMaterialCount = 0;
};


USTRUCT(BlueprintType)
struct FTAPostProcessBucketEntry
{
    GENERATED_BODY()

    // Compact bucket entry: full detail lives in details.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString SourceType;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool Enabled = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableBoolean Unbound;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 Priority;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 BlendRadius;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 BlendWeight;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTANullableFloat32 CameraPostProcessBlendWeight;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 OverrideCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> OverrideCategories;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 WeightedBlendableCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 PostProcessMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString CurrentCaptureApplicability;
};


USTRUCT(BlueprintType)
struct FTAPostProcessCandidateBuckets
{
    GENERATED_BODY()

    // Each bucket is capped at 20 entries. Bucket ordering is
    // deterministic, NOT a performance ranking.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBucketEntry> UnboundPostProcessVolumes;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBucketEntry> BoundedPostProcessVolumes;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBucketEntry> NonZeroPriorityVolumes;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBucketEntry> NonDefaultBlendWeightVolumes;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBucketEntry> CameraPostProcessSources;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBucketEntry> SourcesWithOverrides;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBucketEntry> TopByOverrideCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBucketEntry> SourcesWithWeightedBlendables;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBucketEntry> PostProcessMaterialSources;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBucketEntry> NonZeroWeightedBlendables;
};


USTRUCT(BlueprintType)
struct FTAPostProcessBreakdownEntry
{
    GENERATED_BODY()

    // Generic breakdown row for overrideCategoryBreakdown
    // (Name = category; EntryCount = override field count) and
    // postProcessLocationBreakdown (Name = raw enum name;
    // EntryCount = blendable entry count).

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Name;

    // A source counts once per category / location.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SourceCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 EntryCount = 0;
};


USTRUCT(BlueprintType)
struct FTAPostProcessRenderSummary
{
    GENERATED_BODY()

    // All counters below are based on the FULL loaded-scene
    // scan, never on the truncated buckets or details.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 PostProcessVolumeCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 EnabledPostProcessVolumeCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 DisabledPostProcessVolumeCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 UnboundPostProcessVolumeCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 BoundedPostProcessVolumeCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 CameraComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 CameraWithNonZeroPostProcessBlendWeightCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SettingsSourceCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SettingsSourceWithOverridesCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 TotalSupportedOverrideCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 WeightedBlendableEntryCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 NonZeroWeightedBlendableEntryCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 PostProcessMaterialEntryCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 OtherBlendableEntryCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 UniquePostProcessMaterialCount = 0;

    // Sorted deterministically by Name.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBreakdownEntry> OverrideCategoryBreakdown;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessBreakdownEntry> PostProcessLocationBreakdown;
};


USTRUCT(BlueprintType)
struct FTAPostProcessSemantics
{
    GENERATED_BODY()

    // Each string ends with what the value does NOT prove.

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString PostProcessSource;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Volume;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Camera;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Override;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString OverrideCount;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString WeightedBlendable;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString PostProcessMaterial;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Priority;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Bucket;
};


USTRUCT(BlueprintType)
struct FTAPostProcessSources
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FTAPostProcessSourceDetail> Details;
};


USTRUCT(BlueprintType)
struct FTAPostProcessRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAPostProcessRenderContext Context;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAPostProcessCoverage Coverage;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAPostProcessRenderSummary Summary;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAPostProcessSources Sources;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAPostProcessCandidateBuckets CandidateBuckets;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    FTAPostProcessSemantics Semantics;

    // Non-fatal warning strings, e.g.
    // "POSTPROCESS_VOLUME_QUERY_FAILED: ...".
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    TArray<FString> Warnings;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    int32 SourcesScanned = 0;

    // True when the scanned source count exceeded the details
    // hard cap (32). Summary counts stay complete.
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool SourceDetailsTruncated = false;

    // True when any candidate bucket exceeded its entry cap
    // (20).
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|Scene")
    bool CandidateBucketsTruncated = false;
};


UCLASS(BlueprintType, Hidden)
class TAAGENTTOOLS_API UTASceneRenderToolset : public UToolsetDefinition
{
    GENERATED_BODY()

public:

    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|Scene",
        meta=(AICallable)
    )
    static FTASceneRenderSummary GetSceneRenderSummary();


    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|Scene",
        meta=(AICallable)
    )
    static FTASelectedActorRenderResult GetSelectedActorRenderInfo();


    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|Scene",
        meta=(AICallable)
    )
    static FTAMaterialRenderResult GetMaterialRenderInfo();


    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|Scene",
        meta=(AICallable)
    )
    static FTAShadowRenderResult GetShadowRenderSummary();


    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|Scene",
        meta=(AICallable)
    )
    static FTASceneFoliageRenderResult GetFoliageRenderSummary();


    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|Scene",
        meta=(AICallable)
    )
    static FTABasePassRenderResult GetBasePassRenderSummary();


    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|Scene",
        meta=(AICallable)
    )
    static FTATranslucencyRenderResult GetTranslucencyRenderSummary();


    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|Scene",
        meta=(AICallable)
    )
    static FTAPostProcessRenderResult GetPostProcessRenderSummary();
};