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
    UPROPERTY(BlueprintReadOnly)
    int32 NaniteCVar = -1;

    UPROPERTY(BlueprintReadOnly)
    int32 VirtualShadowMapsCVar = -1;

    UPROPERTY(BlueprintReadOnly)
    int32 DynamicGIMethodCVar = -1;

    UPROPERTY(BlueprintReadOnly)
    int32 ReflectionMethodCVar = -1;

    UPROPERTY(BlueprintReadOnly)
    bool bNaniteEnabled = false;

    UPROPERTY(BlueprintReadOnly)
    bool bVirtualShadowMapsEnabled = false;

    UPROPERTY(BlueprintReadOnly)
    bool bLumenGIConfigured = false;

    UPROPERTY(BlueprintReadOnly)
    bool bLumenReflectionsConfigured = false;

    UPROPERTY(BlueprintReadOnly)
    FString DynamicGIMethod;

    UPROPERTY(BlueprintReadOnly)
    FString ReflectionMethod;
};


USTRUCT(BlueprintType)
struct FTASceneObjectSummary
{
    GENERATED_BODY()

    // 注意：这里只统计当前 Editor World 中“已加载”的 Actor。
    // World Partition 中未加载的 Actor 不包含在这里。
    UPROPERTY(BlueprintReadOnly)
    int32 LoadedActorCount = 0;

    // 普通 UStaticMeshComponent，不包括 ISM / HISM。
    UPROPERTY(BlueprintReadOnly)
    int32 RegularStaticMeshComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 ISMComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 HISMComponentCount = 0;

    // UE 对象层记录的实例总数
    UPROPERTY(BlueprintReadOnly)
    int64 LogicalInstanceCount = 0;

    // 当前 render-side instance buffer 中的实例总数
    UPROPERTY(BlueprintReadOnly)
    int64 RenderInstanceCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 PCGProceduralISMComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int64 GPUProceduralInstanceCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 LightComponentCount = 0;

    // 这里只表示组件配置为 CastShadows，
    // 不等价于“当前帧一定产生了阴影 GPU 工作”。
    UPROPERTY(BlueprintReadOnly)
    int32 ShadowCastingLightComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 PCGComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 GeneratedPCGComponentCount = 0;
};


USTRUCT(BlueprintType)
struct FTASceneRenderSummary
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly)
    FString Message;

    UPROPERTY(BlueprintReadOnly)
    FString LevelPackage;

    UPROPERTY(BlueprintReadOnly)
    FString WorldName;

    UPROPERTY(BlueprintReadOnly)
    int32 ViewportWidth = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 ViewportHeight = 0;

    UPROPERTY(BlueprintReadOnly)
    FString RHI;

    UPROPERTY(BlueprintReadOnly)
    FString ShaderPlatform;

    UPROPERTY(BlueprintReadOnly)
    FTARendererFeatureSummary Renderer;

    UPROPERTY(BlueprintReadOnly)
    FTASceneObjectSummary Scene;
};

USTRUCT(BlueprintType)
struct FTALODTriangleInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    int32 LODIndex = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TriangleCount = 0;
};


USTRUCT(BlueprintType)
struct FTAMaterialRenderInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    int32 SlotIndex = 0;

    UPROPERTY(BlueprintReadOnly)
    FString MaterialName;

    UPROPERTY(BlueprintReadOnly)
    FString MaterialPath;

    UPROPERTY(BlueprintReadOnly)
    FString BlendMode;

    UPROPERTY(BlueprintReadOnly)
    bool bMasked = false;

    UPROPERTY(BlueprintReadOnly)
    bool bTwoSided = false;

    UPROPERTY(BlueprintReadOnly)
    bool bUsesWorldPositionOffset = false;
};


USTRUCT(BlueprintType)
struct FTAStaticMeshComponentRenderInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentClass;

    // StaticMesh / ISM / HISM
    UPROPERTY(BlueprintReadOnly)
    FString ComponentType;

    UPROPERTY(BlueprintReadOnly)
    FString MeshName;

    UPROPERTY(BlueprintReadOnly)
    FString MeshPath;

    UPROPERTY(BlueprintReadOnly)
    FString Mobility;

    UPROPERTY(BlueprintReadOnly)
    bool bVisible = false;

    UPROPERTY(BlueprintReadOnly)
    bool bRegistered = false;

    UPROPERTY(BlueprintReadOnly)
    bool bCastShadow = false;

    UPROPERTY(BlueprintReadOnly)
    bool bNeverDistanceCull = false;

    UPROPERTY(BlueprintReadOnly)
    bool bGPUProceduralISM = false;

    UPROPERTY(BlueprintReadOnly)
    int32 ProceduralInstanceCount = 0;

    // -----------------------------
    // Cull distance
    // -----------------------------

    UPROPERTY(BlueprintReadOnly)
    float MinDrawDistanceUU = 0.0f;

    UPROPERTY(BlueprintReadOnly)
    float MinDrawDistanceMeters = 0.0f;

    UPROPERTY(BlueprintReadOnly)
    float DesiredMaxDrawDistanceUU = 0.0f;

    UPROPERTY(BlueprintReadOnly)
    float DesiredMaxDrawDistanceMeters = 0.0f;

    UPROPERTY(BlueprintReadOnly)
    float CurrentMaxDrawDistanceUU = 0.0f;

    UPROPERTY(BlueprintReadOnly)
    float CurrentMaxDrawDistanceMeters = 0.0f;


    // -----------------------------
    // World-space component bounds
    //
    // UE world units = centimeters.
    // Converted values are generated
    // here so the LLM does not need
    // to perform unit conversion.
    // -----------------------------

    UPROPERTY(BlueprintReadOnly)
    FVector BoundsOriginUU = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly)
    FVector BoundsSizeUU = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly)
    FVector BoundsSizeMeters = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly)
    FVector BoundsSizeKilometers = FVector::ZeroVector;


    // -----------------------------
    // Static Mesh asset
    // -----------------------------

    UPROPERTY(BlueprintReadOnly)
    int32 LODCount = 0;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTALODTriangleInfo> LODs;

    // Asset configuration only.
    // Does not by itself prove that Nanite
    // rendered this component in this frame.
    UPROPERTY(BlueprintReadOnly)
    bool bNaniteConfigured = false;

    UPROPERTY(BlueprintReadOnly)
    bool bHasValidNaniteData = false;

    UPROPERTY(BlueprintReadOnly)
    int32 NaniteTriangleCount = 0;

    // Component-side overrides
    UPROPERTY(BlueprintReadOnly)
    bool bForceDisableNanite = false;

    UPROPERTY(BlueprintReadOnly)
    bool bDisallowNanite = false;


    // -----------------------------
    // ISM / HISM
    // -----------------------------

    UPROPERTY(BlueprintReadOnly)
    int32 LogicalInstanceCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 RenderInstanceCount = 0;


    // -----------------------------
    // Materials
    // -----------------------------

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAMaterialRenderInfo> Materials;

    UPROPERTY(BlueprintReadOnly)
    bool bMaterialsTruncated = false;
};


USTRUCT(BlueprintType)
struct FTAActorRenderInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly)
    FString ActorName;

    UPROPERTY(BlueprintReadOnly)
    FString ActorPath;

    UPROPERTY(BlueprintReadOnly)
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly)
    FVector LocationUU = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly)
    FRotator Rotation = FRotator::ZeroRotator;

    UPROPERTY(BlueprintReadOnly)
    FVector Scale = FVector::OneVector;


    // Actor aggregate bounds
    UPROPERTY(BlueprintReadOnly)
    FVector BoundsOriginUU = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly)
    FVector BoundsSizeUU = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly)
    FVector BoundsSizeMeters = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly)
    FVector BoundsSizeKilometers = FVector::ZeroVector;


    UPROPERTY(BlueprintReadOnly)
    int32 StaticMeshComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAStaticMeshComponentRenderInfo> StaticMeshComponents;

    UPROPERTY(BlueprintReadOnly)
    bool bMeshComponentsTruncated = false;
};


USTRUCT(BlueprintType)
struct FTASelectedActorRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly)
    FString Message;

    // Actual number selected in UE.
    UPROPERTY(BlueprintReadOnly)
    int32 SelectedActorCount = 0;

    // We intentionally limit returned Actors
    // to avoid flooding the Agent context.
    UPROPERTY(BlueprintReadOnly)
    bool bActorsTruncated = false;

    UPROPERTY(BlueprintReadOnly)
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

    UPROPERTY(BlueprintReadOnly)
    bool bHasValue = false;

    UPROPERTY(BlueprintReadOnly)
    float Value = 0.0f;
};


USTRUCT(BlueprintType)
struct FTANullableInt32
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    bool bHasValue = false;

    UPROPERTY(BlueprintReadOnly)
    int32 Value = 0;
};


USTRUCT(BlueprintType)
struct FTANullableBoolean
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    bool bHasValue = false;

    UPROPERTY(BlueprintReadOnly)
    bool Value = false;
};


USTRUCT(BlueprintType)
struct FTAMaterialRenderContext
{
    GENERATED_BODY()

    // E.g. "SM6" — via GetFeatureLevelName(GMaxRHIFeatureLevel).
    UPROPERTY(BlueprintReadOnly)
    FString FeatureLevel;

    // E.g. "PC D3D SM6" — the editor's active shader platform.
    UPROPERTY(BlueprintReadOnly)
    FString ShaderPlatform;

    // E.g. "High" — current scalability material quality level.
    UPROPERTY(BlueprintReadOnly)
    FString MaterialQualityLevel;
};


USTRUCT(BlueprintType)
struct FTAMaterialTextureDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString TextureName;

    UPROPERTY(BlueprintReadOnly)
    FString TexturePath;

    UPROPERTY(BlueprintReadOnly)
    FString TextureClass;

    // Asset-level (source/import) pixel dimensions.
    // null when the texture is not a UTexture2D.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 Width;

    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 Height;

    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 NumMips;

    UPROPERTY(BlueprintReadOnly)
    FString LODGroup;

    UPROPERTY(BlueprintReadOnly)
    bool NeverStream = false;

    // null when the texture is not a UTexture2D.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean VirtualTextureStreaming;
};


USTRUCT(BlueprintType)
struct FTAMaterialDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    int32 SlotIndex = 0;

    // Static mesh asset slot name; "" when unavailable.
    UPROPERTY(BlueprintReadOnly)
    FString SlotName;

    // Component-level override material (never the mesh asset default).
    UPROPERTY(BlueprintReadOnly)
    FString MaterialName;

    UPROPERTY(BlueprintReadOnly)
    FString MaterialPath;

    UPROPERTY(BlueprintReadOnly)
    FString MaterialClass;

    // Base UMaterial at the root of the instance chain.
    // Equal to the material itself when it is a plain UMaterial.
    UPROPERTY(BlueprintReadOnly)
    FString BaseMaterialName;

    UPROPERTY(BlueprintReadOnly)
    FString BaseMaterialPath;

    // Ancestor material paths: immediate parent first, base UMaterial
    // last. Empty when the material is not a UMaterialInstance.
    // Max depth 16 (see MATERIAL_PARENT_DEPTH_LIMIT); cycle-safe.
    UPROPERTY(BlueprintReadOnly)
    TArray<FString> ParentChain;

    // UE enum string, e.g. "Surface", "Deferred Decal".
    UPROPERTY(BlueprintReadOnly)
    FString MaterialDomain;

    // UE enum string, e.g. "Opaque", "Masked", "Translucent".
    UPROPERTY(BlueprintReadOnly)
    FString BlendMode;

    // true when the effective BlendMode is BLEND_Masked.
    UPROPERTY(BlueprintReadOnly)
    bool Masked = false;

    // From the engine's official IsTranslucentBlendMode().
    UPROPERTY(BlueprintReadOnly)
    bool Translucent = false;

    UPROPERTY(BlueprintReadOnly)
    bool TwoSided = false;

    UPROPERTY(BlueprintReadOnly)
    bool UsesWorldPositionOffset = false;

    // Opacity mask clip value for masked materials.
    // null when the material is not masked (not applicable) or the
    // value cannot be obtained reliably. Never guessed.
    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 OpacityMaskClipValue;

    UPROPERTY(BlueprintReadOnly)
    int32 UsedTextureCount = 0;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAMaterialTextureDetail> UsedTextures;

    UPROPERTY(BlueprintReadOnly)
    bool TexturesTruncated = false;
};


USTRUCT(BlueprintType)
struct FTAMeshComponentMaterialDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentClass;

    // "" when the component has no static mesh assigned.
    UPROPERTY(BlueprintReadOnly)
    FString MeshName;

    // Effective material slot count on the component
    // (component overrides included).
    UPROPERTY(BlueprintReadOnly)
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAMaterialDetail> Materials;

    UPROPERTY(BlueprintReadOnly)
    bool MaterialsTruncated = false;
};


USTRUCT(BlueprintType)
struct FTAActorMaterialDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly)
    FString ActorName;

    UPROPERTY(BlueprintReadOnly)
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAMeshComponentMaterialDetail> MeshComponents;

    UPROPERTY(BlueprintReadOnly)
    bool ComponentsTruncated = false;
};


USTRUCT(BlueprintType)
struct FTAMaterialRenderSummary
{
    GENERATED_BODY()

    // Counts cover the reported (non-truncated) material entries.
    // "Unique" = deduplicated by material/texture path.

    UPROPERTY(BlueprintReadOnly)
    int32 UniqueMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 UniqueTextureCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 MaskedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TranslucentMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TwoSidedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 WpoMaterialCount = 0;
};


USTRUCT(BlueprintType)
struct FTAMaterialSemantics
{
    GENERATED_BODY()

    // Each string ends with "This alone does not prove ...".

    UPROPERTY(BlueprintReadOnly)
    FString Masked;

    UPROPERTY(BlueprintReadOnly)
    FString TwoSided;

    UPROPERTY(BlueprintReadOnly)
    FString UsesWorldPositionOffset;

    UPROPERTY(BlueprintReadOnly)
    FString TextureDimensions;
};


USTRUCT(BlueprintType)
struct FTAMaterialRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly)
    FString Message;

    UPROPERTY(BlueprintReadOnly)
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly)
    FTAMaterialRenderContext Context;

    UPROPERTY(BlueprintReadOnly)
    int32 SelectedActorCount = 0;

    UPROPERTY(BlueprintReadOnly)
    bool ActorsTruncated = false;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAActorMaterialDetail> Actors;

    UPROPERTY(BlueprintReadOnly)
    FTAMaterialRenderSummary Summary;

    UPROPERTY(BlueprintReadOnly)
    FTAMaterialSemantics Semantics;

    // Non-fatal warning strings, e.g. "MATERIAL_NULL: ...".
    UPROPERTY(BlueprintReadOnly)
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

    UPROPERTY(BlueprintReadOnly)
    FString LevelPackage;

    UPROPERTY(BlueprintReadOnly)
    FString WorldName;

    // r.Shadow.Virtual.Enable > 0 at query time.
    UPROPERTY(BlueprintReadOnly)
    bool VirtualShadowMapsEnabled = false;

    // E.g. "SM6" — via GetFeatureLevelName(GMaxRHIFeatureLevel).
    UPROPERTY(BlueprintReadOnly)
    FString FeatureLevel;

    // E.g. "PC D3D SM6" — the editor's active shader platform.
    UPROPERTY(BlueprintReadOnly)
    FString ShaderPlatform;
};


USTRUCT(BlueprintType)
struct FTAShadowedLightInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly)
    FString ActorName;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentClass;

    // "Directional" | "Point" | "Spot" | "Rect" | "Other".
    UPROPERTY(BlueprintReadOnly)
    FString LightType;

    UPROPERTY(BlueprintReadOnly)
    FString Mobility;

    UPROPERTY(BlueprintReadOnly)
    bool Visible = false;

    UPROPERTY(BlueprintReadOnly)
    bool AffectsWorld = false;

    UPROPERTY(BlueprintReadOnly)
    bool CastShadows = false;

    // Always readable in UE 5.8; wrapped as nullable per schema.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean CastStaticShadows;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean CastDynamicShadows;

    // Total energy that the light emits.
    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 Intensity;

    // null for directional lights (not applicable).
    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 AttenuationRadiusUU;

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 AttenuationRadiusMeters;

    // From ULightComponent; scales shadowmap resolution.
    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 ShadowResolutionScale;
};


USTRUCT(BlueprintType)
struct FTAShadowCasterMaterialFeatures
{
    GENERATED_BODY()

    // Aggregated over the component's material slots.
    // Named without the b-prefix so the JSON keys stay
    // "anyMasked" / "anyTwoSided" / "anyWPO" per schema.
    UPROPERTY(BlueprintReadOnly)
    int32 MaskedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TwoSidedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 WpoMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    bool AnyMasked = false;

    UPROPERTY(BlueprintReadOnly)
    bool AnyTwoSided = false;

    UPROPERTY(BlueprintReadOnly)
    bool AnyWPO = false;
};


USTRUCT(BlueprintType)
struct FTAShadowCasterDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly)
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentClass;

    // "StaticMesh" | "ISM" | "HISM" | "PCGProceduralISM" | "SkeletalMesh".
    UPROPERTY(BlueprintReadOnly)
    FString ComponentType;

    // "" when no mesh asset is assigned.
    UPROPERTY(BlueprintReadOnly)
    FString MeshName;

    UPROPERTY(BlueprintReadOnly)
    FString Mobility;

    // Caster gate: only CastShadow == true components are collected.
    UPROPERTY(BlueprintReadOnly)
    bool CastShadow = false;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean CastStaticShadow;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean CastDynamicShadow;

    // null when the component type has no instance data (e.g. SMC).
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 LogicalInstanceCount;

    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 RenderInstanceCount;

    // PCGProceduralISM only; null otherwise.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 ProceduralInstanceCount;

    // Component world-space bounds (UE units = cm, converted here).
    UPROPERTY(BlueprintReadOnly)
    FVector BoundsSizeMeters = FVector::ZeroVector;

    // Asset configuration only (StaticMesh->IsNaniteEnabled()).
    // Does NOT prove that Nanite rendered this component.
    // null when not applicable (e.g. skeletal meshes).
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean NaniteConfigured;

    UPROPERTY(BlueprintReadOnly)
    bool HasValidNaniteData = false;

    // Component-side Nanite overrides.
    UPROPERTY(BlueprintReadOnly)
    bool ForceDisableNanite = false;

    UPROPERTY(BlueprintReadOnly)
    bool DisallowNanite = false;

    // Effective material slot count on the component.
    UPROPERTY(BlueprintReadOnly)
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly)
    FTAShadowCasterMaterialFeatures MaterialFeatures;
};


USTRUCT(BlueprintType)
struct FTAShadowCasterCandidates
{
    GENERATED_BODY()

    // Each bucket is capped at MaxCandidateBucketEntries.
    // A caster may legitimately appear in multiple buckets.
    // Bucket ordering is deterministic, NOT a performance ranking.

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAShadowCasterDetail> TopByInstanceCount;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAShadowCasterDetail> TopByBoundsSize;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAShadowCasterDetail> WpoCasters;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAShadowCasterDetail> MaskedCasters;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAShadowCasterDetail> TwoSidedCasters;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAShadowCasterDetail> MovableCasters;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAShadowCasterDetail> NonNaniteCasters;
};


USTRUCT(BlueprintType)
struct FTAShadowRenderSummary
{
    GENERATED_BODY()

    // Counts only. Based on the FULL loaded-scene scan,
    // never on the truncated candidate buckets.
    // No field here is a performance verdict.

    UPROPERTY(BlueprintReadOnly)
    int32 TotalLightCount = 0;

    // Lights configured with CastShadows && bAffectsWorld
    // (same口径 as GetSceneRenderSummary).
    UPROPERTY(BlueprintReadOnly)
    int32 ShadowCastingLightCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 ShadowCasterComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 StaticMeshCasterCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 IsmCasterCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 HismCasterCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 PcgProceduralCasterCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 StaticMobilityCasterCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 StationaryMobilityCasterCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 MovableMobilityCasterCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 NaniteConfiguredCasterCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 NonNaniteConfiguredCasterCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 MaskedCasterCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TwoSidedCasterCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 WpoCasterCount = 0;

    // Casters that are BOTH masked and WPO.
    UPROPERTY(BlueprintReadOnly)
    int32 MaskedAndWpoCasterCount = 0;

    // Instance totals across shadow caster components only.
    UPROPERTY(BlueprintReadOnly)
    int64 TotalLogicalInstances = 0;

    UPROPERTY(BlueprintReadOnly)
    int64 TotalRenderInstances = 0;

    UPROPERTY(BlueprintReadOnly)
    int64 TotalProceduralInstances = 0;
};


USTRUCT(BlueprintType)
struct FTAShadowSemantics
{
    GENERATED_BODY()

    // Each string ends with "This alone does not prove ...".

    UPROPERTY(BlueprintReadOnly)
    FString WpoCaster;

    UPROPERTY(BlueprintReadOnly)
    FString MaskedCaster;

    UPROPERTY(BlueprintReadOnly)
    FString TwoSidedCaster;

    UPROPERTY(BlueprintReadOnly)
    FString NonNaniteCaster;

    UPROPERTY(BlueprintReadOnly)
    FString Bounds;

    UPROPERTY(BlueprintReadOnly)
    FString InstanceCount;
};


USTRUCT(BlueprintType)
struct FTAShadowRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly)
    FString Message;

    UPROPERTY(BlueprintReadOnly)
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly)
    FTAShadowRenderContext Context;

    UPROPERTY(BlueprintReadOnly)
    FTAShadowRenderSummary Summary;

    // Only lights with CastShadows == true are listed.
    UPROPERTY(BlueprintReadOnly)
    TArray<FTAShadowedLightInfo> ShadowedLights;

    UPROPERTY(BlueprintReadOnly)
    FTAShadowCasterCandidates CasterCandidates;

    UPROPERTY(BlueprintReadOnly)
    FTAShadowSemantics Semantics;

    // Non-fatal warning strings, e.g. "CASTER_QUERY_FAILED: ...".
    UPROPERTY(BlueprintReadOnly)
    TArray<FString> Warnings;

    // True when the total shadow caster count exceeded
    // MaxCasterDetailsHardLimit (32): the candidate buckets then
    // cannot represent every caster. Summary counts stay complete.
    UPROPERTY(BlueprintReadOnly)
    bool CasterDetailsTruncated = false;

    // True when any candidate bucket exceeded its entry cap
    // (20): some eligible candidates were dropped from that bucket.
    UPROPERTY(BlueprintReadOnly)
    bool CandidateBucketsTruncated = false;
};


// --------------------------------------------------------------
// GetFoliageRenderSummary() structs
// --------------------------------------------------------------


USTRUCT(BlueprintType)
struct FTASceneFoliageContext
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString LevelPackage;

    UPROPERTY(BlueprintReadOnly)
    FString WorldName;

    UPROPERTY(BlueprintReadOnly)
    bool NaniteEnabled = false;

    UPROPERTY(BlueprintReadOnly)
    bool VirtualShadowMapsEnabled = false;

    UPROPERTY(BlueprintReadOnly)
    FString FeatureLevel;

    UPROPERTY(BlueprintReadOnly)
    FString ShaderPlatform;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageCulling
{
    GENERATED_BODY()

    // ISM-family / PCGProceduralISM only via GetCullDistances();
    // null for other component types (no such API).

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 StartCullDistanceUU;

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 StartCullDistanceMeters;

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 EndCullDistanceUU;

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 EndCullDistanceMeters;

    // LDMaxDrawDistance ("Desired Max Draw Distance"),
    // exists on every primitive.
    UPROPERTY(BlueprintReadOnly)
    float MaxDrawDistanceUU = 0.0f;

    UPROPERTY(BlueprintReadOnly)
    float MaxDrawDistanceMeters = 0.0f;

    // CachedMaxDrawDistance; 0 indicates the primitive
    // should not be culled by distance.
    UPROPERTY(BlueprintReadOnly)
    float CachedMaxDrawDistanceUU = 0.0f;

    UPROPERTY(BlueprintReadOnly)
    float CachedMaxDrawDistanceMeters = 0.0f;

    // EndCullDistance > 0 ("0 disables"). null when the component
    // type exposes no start/end cull distance API.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean FiniteEndCullDistance;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageLODInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    int32 LodIndex = 0;

    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 TriangleCount;

    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 VertexCount;

    // FPerPlatformFloat::Default of RenderData->ScreenSize[LOD].
    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 ScreenSize;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageLOD
{
    GENERATED_BODY()

    // Asset configuration only. null when no mesh asset is assigned.

    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 LodCount;

    // UStaticMeshComponent::ForcedLodModel.
    // "If 0, auto-select LOD level. If > 0, force to (ForcedLodModel-1)".
    UPROPERTY(BlueprintReadOnly)
    int32 ForcedLOD = 0;

    // UStaticMeshComponent::MinLOD ("smallest LOD that will be used",
    // ignored when ForcedLOD is enabled).
    UPROPERTY(BlueprintReadOnly)
    int32 MinLOD = 0;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTASceneFoliageLODInfo> Lods;

    // Intentionally always null: this tool does not read
    // current-frame LOD state.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 CurrentFrameLOD;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageMaterialInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    int32 SlotIndex = 0;

    UPROPERTY(BlueprintReadOnly)
    FString MaterialName;

    // "Opaque" | "Masked" | "Translucent" | ... (GetBlendModeString).
    UPROPERTY(BlueprintReadOnly)
    FString BlendMode;

    UPROPERTY(BlueprintReadOnly)
    bool Masked = false;

    UPROPERTY(BlueprintReadOnly)
    bool TwoSided = false;

    UPROPERTY(BlueprintReadOnly)
    bool UsesWorldPositionOffset = false;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageMaterialFeatures
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    int32 MaskedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TwoSidedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 WpoMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    bool AnyMasked = false;

    UPROPERTY(BlueprintReadOnly)
    bool AnyTwoSided = false;

    UPROPERTY(BlueprintReadOnly)
    bool AnyWPO = false;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageComponent
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly)
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentClass;

    // "LandscapeGrass" | "Foliage" | "PCGProceduralISM"
    // (class-based detection, no name-string heuristics).
    UPROPERTY(BlueprintReadOnly)
    FString SourceCategory;

    // "ISM" | "HISM" | "Other" (e.g. PCGProceduralISM derives
    // from UStaticMeshComponent, not from the ISM family).
    UPROPERTY(BlueprintReadOnly)
    FString InstanceComponentType;

    // "" when no mesh asset is assigned.
    UPROPERTY(BlueprintReadOnly)
    FString MeshName;

    UPROPERTY(BlueprintReadOnly)
    FString MeshPath;

    UPROPERTY(BlueprintReadOnly)
    FString Mobility;

    UPROPERTY(BlueprintReadOnly)
    bool Visible = false;

    UPROPERTY(BlueprintReadOnly)
    bool Registered = false;

    UPROPERTY(BlueprintReadOnly)
    bool CastShadow = false;

    // null when the component type has no such instance data.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 LogicalInstanceCount;

    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 RenderInstanceCount;

    // PCGProceduralISM only; null otherwise.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 ProceduralInstanceCount;

    // Component world-space bounds (UE units = cm, converted here).
    UPROPERTY(BlueprintReadOnly)
    FVector BoundsSizeMeters = FVector::ZeroVector;

    // Asset configuration only (StaticMesh->IsNaniteEnabled()).
    // Does NOT prove that Nanite rendered this component.
    // null when no mesh asset is assigned.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean NaniteConfigured;

    // null when no mesh asset is assigned.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean HasValidNaniteData;

    UPROPERTY(BlueprintReadOnly)
    FTASceneFoliageCulling Culling;

    UPROPERTY(BlueprintReadOnly)
    FTASceneFoliageLOD Lod;

    UPROPERTY(BlueprintReadOnly)
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTASceneFoliageMaterialInfo> Materials;

    UPROPERTY(BlueprintReadOnly)
    FTASceneFoliageMaterialFeatures MaterialFeatures;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageBucketEntry
{
    GENERATED_BODY()

    // Compressed bucket entry: caster detail lives in
    // components.details; buckets keep only the fields needed
    // for the bucket's own focus plus identity.

    UPROPERTY(BlueprintReadOnly)
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly)
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentClass;

    UPROPERTY(BlueprintReadOnly)
    FString SourceCategory;

    UPROPERTY(BlueprintReadOnly)
    FString InstanceComponentType;

    UPROPERTY(BlueprintReadOnly)
    FString MeshName;

    UPROPERTY(BlueprintReadOnly)
    FString Mobility;

    UPROPERTY(BlueprintReadOnly)
    bool CastShadow = false;

    // Display-ordering value only, NOT a performance ranking.
    // Source: "procedural" | "render" | "logical" | "none".
    UPROPERTY(BlueprintReadOnly)
    int32 InstanceRankingValue = 0;

    UPROPERTY(BlueprintReadOnly)
    FString InstanceRankingSource;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean NaniteConfigured;

    // LOD 0 triangle count of the mesh asset (never multiplied
    // by instance count). null when unavailable.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 Lod0TriangleCount;

    // null when the component type exposes no start/end
    // cull distance API.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean FiniteEndCullDistance;

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 EndCullDistanceMeters;

    UPROPERTY(BlueprintReadOnly)
    FTASceneFoliageMaterialFeatures MaterialFeatures;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageCandidateBuckets
{
    GENERATED_BODY()

    // Each bucket is capped at MaxFoliageBucketEntries (20).
    // A component may legitimately appear in multiple buckets.
    // Bucket ordering is deterministic, NOT a performance ranking.

    UPROPERTY(BlueprintReadOnly)
    TArray<FTASceneFoliageBucketEntry> TopByInstanceCount;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTASceneFoliageBucketEntry> TopByLOD0TriangleCount;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTASceneFoliageBucketEntry> MaskedComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTASceneFoliageBucketEntry> TwoSidedComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTASceneFoliageBucketEntry> WpoComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTASceneFoliageBucketEntry> MaskedTwoSidedWpoComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTASceneFoliageBucketEntry> ShadowCasters;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTASceneFoliageBucketEntry> NonNaniteComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTASceneFoliageBucketEntry> NoFiniteCullDistance;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageSummary
{
    GENERATED_BODY()

    // All 19 counters below are based on the FULL loaded-scene scan,
    // never on truncated buckets.

    // Categorized components (LandscapeGrass + Foliage + PCG).
    UPROPERTY(BlueprintReadOnly)
    int32 FoliageComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 LandscapeGrassComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 FoliageInstancedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 PcgProceduralIsmComponentCount = 0;

    // Categorized components by instance component type:
    // ISM / HISM / Other (e.g. PCGProceduralISM). Their sum
    // equals foliageComponentCount.
    UPROPERTY(BlueprintReadOnly)
    int32 IsmComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 HismComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 OtherInstanceComponentCount = 0;

    // ISM-family components OUTSIDE the three foliage categories.
    // Background scan fact only; NOT part of the foliage
    // population (not in foliageComponentCount nor in
    // ISM / HISM / Other above).
    UPROPERTY(BlueprintReadOnly)
    int32 UncategorizedISMFamilyComponentCount = 0;

    // Unique mesh asset path among categorized components.
    UPROPERTY(BlueprintReadOnly)
    int32 UniqueMeshCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int64 TotalLogicalInstances = 0;

    UPROPERTY(BlueprintReadOnly)
    int64 TotalRenderInstances = 0;

    UPROPERTY(BlueprintReadOnly)
    int64 TotalProceduralInstances = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 ShadowCastingComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 NaniteConfiguredComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 NonNaniteConfiguredComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 MaskedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TwoSidedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 WpoComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 MaskedTwoSidedWpoComponentCount = 0;

    // Counted only when FiniteEndCullDistance is confirmed
    // (null components are excluded from both counters).
    UPROPERTY(BlueprintReadOnly)
    int32 ComponentsWithFiniteCullDistance = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 ComponentsWithoutFiniteCullDistance = 0;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageSemantics
{
    GENERATED_BODY()

    // Each string ends with what the value does NOT prove.

    UPROPERTY(BlueprintReadOnly)
    FString InstanceCount;

    UPROPERTY(BlueprintReadOnly)
    FString NaniteConfigured;

    UPROPERTY(BlueprintReadOnly)
    FString CullDistance;

    UPROPERTY(BlueprintReadOnly)
    FString Lod;

    UPROPERTY(BlueprintReadOnly)
    FString MaterialFeatures;

    UPROPERTY(BlueprintReadOnly)
    FString Bounds;

    UPROPERTY(BlueprintReadOnly)
    FString InstanceRanking;

    UPROPERTY(BlueprintReadOnly)
    FString Buckets;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageComponents
{
    GENERATED_BODY()

    // Full details for every categorized component, sorted by
    // (actorLabel, componentName), capped at
    // MaxFoliageDetailsHardLimit. Summary counts stay complete.
    UPROPERTY(BlueprintReadOnly)
    TArray<FTASceneFoliageComponent> Details;
};


USTRUCT(BlueprintType)
struct FTASceneFoliageRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly)
    FString Message;

    UPROPERTY(BlueprintReadOnly)
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly)
    FTASceneFoliageContext Context;

    UPROPERTY(BlueprintReadOnly)
    FTASceneFoliageSummary Summary;

    UPROPERTY(BlueprintReadOnly)
    FTASceneFoliageComponents Components;

    UPROPERTY(BlueprintReadOnly)
    FTASceneFoliageCandidateBuckets CandidateBuckets;

    UPROPERTY(BlueprintReadOnly)
    FTASceneFoliageSemantics Semantics;

    // Non-fatal warning strings, e.g.
    // "FOLIAGE_CULL_QUERY_FAILED: ...".
    UPROPERTY(BlueprintReadOnly)
    TArray<FString> Warnings;

    // Total categorized components found by the full scan.
    UPROPERTY(BlueprintReadOnly)
    int32 ComponentsScanned = 0;

    // True when the categorized component count exceeded
    // MaxFoliageDetailsHardLimit (32): components.details
    // cannot represent every component. Summary counts stay
    // complete.
    UPROPERTY(BlueprintReadOnly)
    bool ComponentDetailsTruncated = false;

    // True when any candidate bucket exceeded its entry cap
    // (20): some eligible components were dropped from that
    // bucket.
    UPROPERTY(BlueprintReadOnly)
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

    UPROPERTY(BlueprintReadOnly)
    FString LevelPackage;

    UPROPERTY(BlueprintReadOnly)
    FString WorldName;

    UPROPERTY(BlueprintReadOnly)
    bool NaniteEnabled = false;

    UPROPERTY(BlueprintReadOnly)
    bool VirtualShadowMapsEnabled = false;

    UPROPERTY(BlueprintReadOnly)
    FString FeatureLevel;

    UPROPERTY(BlueprintReadOnly)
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
    UPROPERTY(BlueprintReadOnly)
    bool ConfiguredMainPassCandidate = false;

    // null only when the component itself is invalid
    // (otherwise the bit is always readable).
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean RenderInMainPass;

    UPROPERTY(BlueprintReadOnly)
    bool HasSurfaceOpaqueMaterial = false;

    UPROPERTY(BlueprintReadOnly)
    bool HasSurfaceMaskedMaterial = false;

    UPROPERTY(BlueprintReadOnly)
    bool HasSurfaceOpaqueOrMaskedMaterial = false;

    UPROPERTY(BlueprintReadOnly)
    bool HasTranslucentMaterial = false;

    // Deterministic human-readable gate explanation, e.g.
    // "not registered", "bRenderInMainPass is false",
    // "no surface opaque or masked material slot".
    UPROPERTY(BlueprintReadOnly)
    TArray<FString> Basis;
};


USTRUCT(BlueprintType)
struct FTABasePassMaterialInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    int32 SlotIndex = 0;

    UPROPERTY(BlueprintReadOnly)
    FString MaterialName;

    // Base UMaterial's MaterialDomain property (via GetMaterial()),
    // raw enum name (e.g. "MD_Surface") — same口径 as
    // GetMaterialRenderInfo(). "" when the base material cannot
    // be resolved; never guessed.
    UPROPERTY(BlueprintReadOnly)
    FString MaterialDomain;

    // "Opaque" | "Masked" | "Translucent" | ...
    // (shared TAMaterialPrivate::GetBlendModeString).
    UPROPERTY(BlueprintReadOnly)
    FString BlendMode;

    // BlendMode == BLEND_Masked exactly (shared
    // TAMaterialPrivate口径; not UMaterial::IsMasked()).
    UPROPERTY(BlueprintReadOnly)
    bool Masked = false;

    UPROPERTY(BlueprintReadOnly)
    bool TwoSided = false;

    UPROPERTY(BlueprintReadOnly)
    bool UsesWorldPositionOffset = false;

    // GetShadingModels().HasShadingModel(MSM_SingleLayerWater).
    // null when the material cannot be queried.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean HasSingleLayerWaterShadingModel;
};


USTRUCT(BlueprintType)
struct FTABasePassMaterialFeatures
{
    GENERATED_BODY()

    // Aggregated over the component's material slots.
    // Named without the b-prefix so the JSON keys stay
    // "anyOpaque" / "anyMasked" / ... per schema.

    UPROPERTY(BlueprintReadOnly)
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 SurfaceMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 OpaqueMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 MaskedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TranslucentMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TwoSidedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 WpoMaterialCount = 0;

    // At least one slot is Surface (MD_Surface) with
    // Opaque blend mode.
    UPROPERTY(BlueprintReadOnly)
    bool AnyOpaque = false;

    UPROPERTY(BlueprintReadOnly)
    bool AnyMasked = false;

    UPROPERTY(BlueprintReadOnly)
    bool AnyTranslucent = false;

    UPROPERTY(BlueprintReadOnly)
    bool AnyTwoSided = false;

    UPROPERTY(BlueprintReadOnly)
    bool AnyWPO = false;

    // At least one slot is Surface (MD_Surface) with Opaque or
    // Masked blend mode.
    UPROPERTY(BlueprintReadOnly)
    bool AnyOpaqueOrMaskedSurface = false;

    // null when no material slot could be queried at all.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean AnySingleLayerWater;
};


USTRUCT(BlueprintType)
struct FTABasePassComponentDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly)
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentClass;

    // "LandscapeGrass" | "Foliage" | "PCGProceduralISM" |
    // "HISM" | "ISM" | "SkeletalMesh" | "StaticMesh" |
    // "OtherMesh". Most-derived class, mutually exclusive,
    // class checks only (never name-string heuristics).
    UPROPERTY(BlueprintReadOnly)
    FString ComponentCategory;

    // "" when the mesh type has no mesh asset assigned.
    UPROPERTY(BlueprintReadOnly)
    FString MeshName;

    UPROPERTY(BlueprintReadOnly)
    FString MeshPath;

    UPROPERTY(BlueprintReadOnly)
    FString Mobility;

    UPROPERTY(BlueprintReadOnly)
    bool Registered = false;

    UPROPERTY(BlueprintReadOnly)
    bool Visible = false;

    // USceneComponent::bHiddenInGame configuration bit.
    UPROPERTY(BlueprintReadOnly)
    bool HiddenInGame = false;

    UPROPERTY(BlueprintReadOnly)
    bool CastShadow = false;

    // UPrimitiveComponent::bRenderInDepthPass configuration bit.
    // A configuration fact only: does NOT prove current-frame
    // PrePass or depth-pass draw submission. null only when the
    // component itself is invalid (otherwise always readable).
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean RenderInDepthPass;

    // null when the component type has no such instance data.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 LogicalInstanceCount;

    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 RenderInstanceCount;

    // PCGProceduralISM only; null otherwise.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 ProceduralInstanceCount;

    // Component world-space bounds (UE units = cm, converted here).
    UPROPERTY(BlueprintReadOnly)
    FVector BoundsSizeMeters = FVector::ZeroVector;

    // Asset configuration only. null when the component has no
    // Nanite-capable semantics (skeletal / other mesh / no mesh
    // asset): null is unknown, NOT "non-Nanite".
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean NaniteConfigured;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean HasValidNaniteData;

    // Asset LOD 0 triangle count (StaticMesh->GetNumTriangles(0)),
    // same口径 as the foliage tool's LOD facts. null when no
    // static mesh asset or no render data.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 Lod0TriangleCount;

    UPROPERTY(BlueprintReadOnly)
    FTABasePassRelevance BasePassRelevance;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassMaterialInfo> Materials;

    UPROPERTY(BlueprintReadOnly)
    FTABasePassMaterialFeatures MaterialFeatures;
};


USTRUCT(BlueprintType)
struct FTABasePassBucketEntry
{
    GENERATED_BODY()

    // Compressed bucket entry: full detail lives in details;
    // buckets keep only the 20 whitelisted fields below.

    UPROPERTY(BlueprintReadOnly)
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly)
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentClass;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentCategory;

    UPROPERTY(BlueprintReadOnly)
    FString MeshName;

    UPROPERTY(BlueprintReadOnly)
    FString Mobility;

    UPROPERTY(BlueprintReadOnly)
    bool Visible = false;

    UPROPERTY(BlueprintReadOnly)
    bool Registered = false;

    UPROPERTY(BlueprintReadOnly)
    bool CastShadow = false;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean RenderInMainPass;

    // UPrimitiveComponent::bRenderInDepthPass configuration bit
    // (same semantics as the detail field).
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean RenderInDepthPass;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean NaniteConfigured;

    // Asset HasValidNaniteData() fact; null when no Nanite-capable
    // semantics (mirrors the detail field).
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean HasValidNaniteData;

    // Display-ordering value only, NOT a performance ranking.
    // Source: "procedural" | "render" | "logical" | "none".
    UPROPERTY(BlueprintReadOnly)
    int32 InstanceRankingValue = 0;

    UPROPERTY(BlueprintReadOnly)
    FString InstanceRankingSource;

    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 Lod0TriangleCount;

    UPROPERTY(BlueprintReadOnly)
    FVector BoundsSizeMeters = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly)
    FTABasePassMaterialFeatures MaterialFeatures;

    UPROPERTY(BlueprintReadOnly)
    FTABasePassRelevance BasePassRelevance;
};


USTRUCT(BlueprintType)
struct FTABasePassCandidateBuckets
{
    GENERATED_BODY()

    // Each bucket is capped at MaxBasePassBucketEntries (20).
    // A component may legitimately appear in multiple buckets.
    // Bucket ordering is deterministic, NOT a performance ranking.

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> TopByInstanceCount;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> TopByLOD0TriangleCount;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> TopByBoundsSize;

    // Material-slot structural ordering only (slot count desc),
    // NOT a shader cost ranking.
    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> TopByMaterialSlotCount;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> ConfiguredMainPassCandidates;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> MaskedComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> TwoSidedComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> WpoComponents;

    // anyMasked && anyTwoSided && anyWPO. Configuration
    // population sample only: does not imply high overdraw,
    // high vertex cost, or high GPU cost.
    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> MaskedTwoSidedWpoComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> TranslucentComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> OpaqueComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> MixedOpaqueMaskedComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> NaniteComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> NonNaniteComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> RenderInMainPassFalseComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassBucketEntry> SingleLayerWaterComponents;
};


USTRUCT(BlueprintType)
struct FTABasePassRenderSummary
{
    GENERATED_BODY()

    // All 37 counters below are based on the FULL loaded-scene
    // scan, never on the truncated buckets or details.
    // The three instance families are never summed.

    UPROPERTY(BlueprintReadOnly)
    int32 MeshComponentCount = 0;

    // Mutually exclusive categories; their sum equals
    // meshComponentCount.
    UPROPERTY(BlueprintReadOnly)
    int32 LandscapeGrassComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 FoliageComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 PcgProceduralIsmComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 HismComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 IsmComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 SkeletalMeshComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 StaticMeshComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 OtherMeshComponentCount = 0;

    // Tri-state Nanite facts. Components without Nanite-capable
    // semantics (skeletal / other mesh / no mesh asset) count as
    // naniteUnknown, NOT as non-Nanite. Sum of the three equals
    // meshComponentCount.
    UPROPERTY(BlueprintReadOnly)
    int32 NaniteConfiguredComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 NonNaniteConfiguredComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 NaniteUnknownComponentCount = 0;

    // IsVisible() / IsRegistered() loaded-scene facts.
    UPROPERTY(BlueprintReadOnly)
    int32 VisibleComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 NotVisibleComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 RegisteredComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 UnregisteredComponentCount = 0;

    // bRenderInMainPass tri-state (unknown = component invalid).
    UPROPERTY(BlueprintReadOnly)
    int32 RenderInMainPassTrueCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 RenderInMainPassFalseCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 RenderInMainPassUnknownCount = 0;

    // bRenderInDepthPass tri-state (unknown = component invalid).
    UPROPERTY(BlueprintReadOnly)
    int32 RenderInDepthPassTrueCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 RenderInDepthPassFalseCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 RenderInDepthPassUnknownCount = 0;

    // Passed the full loaded-scene BasePass configuration gate.
    UPROPERTY(BlueprintReadOnly)
    int32 ConfiguredMainPassCandidateCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 SurfaceOpaqueOrMaskedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 OpaqueComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 MaskedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TwoSidedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 WpoComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 MixedOpaqueMaskedComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 SingleLayerWaterComponentCount = 0;

    // Unique resolved mesh asset identities in the full scan
    // (deduplicated by stable asset path; null meshes are not
    // included).
    UPROPERTY(BlueprintReadOnly)
    int32 UniqueMeshCount = 0;

    // Unique assigned UMaterialInterface identities across all
    // resolved material slots of the full scan (deduplicated by
    // stable asset path, never by display name; unresolvable
    // materials are not included).
    UPROPERTY(BlueprintReadOnly)
    int32 UniqueMaterialCount = 0;

    // castShadow == true component count in the full scan.
    UPROPERTY(BlueprintReadOnly)
    int32 ShadowCastingComponentCount = 0;

    // Instance totals across ALL mesh components. The three
    // families measure different things and are never summed.
    UPROPERTY(BlueprintReadOnly)
    int64 TotalLogicalInstances = 0;

    UPROPERTY(BlueprintReadOnly)
    int64 TotalRenderInstances = 0;

    UPROPERTY(BlueprintReadOnly)
    int64 TotalProceduralInstances = 0;
};


USTRUCT(BlueprintType)
struct FTABasePassSemantics
{
    GENERATED_BODY()

    // Each string ends with what the value does NOT prove.

    UPROPERTY(BlueprintReadOnly)
    FString ComponentCategory;

    UPROPERTY(BlueprintReadOnly)
    FString ConfiguredMainPassCandidate;

    UPROPERTY(BlueprintReadOnly)
    FString RenderInMainPass;

    UPROPERTY(BlueprintReadOnly)
    FString RenderInDepthPass;

    UPROPERTY(BlueprintReadOnly)
    FString CurrentFrameVisibility;

    UPROPERTY(BlueprintReadOnly)
    FString Material;

    UPROPERTY(BlueprintReadOnly)
    FString Lod;

    UPROPERTY(BlueprintReadOnly)
    FString Lod0Triangles;

    UPROPERTY(BlueprintReadOnly)
    FString InstanceCount;

    UPROPERTY(BlueprintReadOnly)
    FString NaniteConfigured;

    UPROPERTY(BlueprintReadOnly)
    FString MaterialDomain;

    UPROPERTY(BlueprintReadOnly)
    FString BlendMode;

    UPROPERTY(BlueprintReadOnly)
    FString Masked;

    UPROPERTY(BlueprintReadOnly)
    FString TwoSided;

    UPROPERTY(BlueprintReadOnly)
    FString WorldPositionOffset;

    UPROPERTY(BlueprintReadOnly)
    FString SingleLayerWater;

    UPROPERTY(BlueprintReadOnly)
    FString Bounds;

    UPROPERTY(BlueprintReadOnly)
    FString Buckets;
};


USTRUCT(BlueprintType)
struct FTABasePassRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly)
    FString Message;

    UPROPERTY(BlueprintReadOnly)
    int32 SchemaVersion = 2;

    UPROPERTY(BlueprintReadOnly)
    FTABasePassRenderContext Context;

    UPROPERTY(BlueprintReadOnly)
    FTABasePassRenderSummary Summary;

    UPROPERTY(BlueprintReadOnly)
    FTABasePassCandidateBuckets CandidateBuckets;

    UPROPERTY(BlueprintReadOnly)
    FTABasePassSemantics Semantics;

    // Non-fatal warning strings, e.g.
    // "BASEPASS_MESH_QUERY_FAILED: ...".
    UPROPERTY(BlueprintReadOnly)
    TArray<FString> Warnings;

    // Sorted by (actorLabel, componentName, actorClass),
    // capped at MaxBasePassDetailsHardLimit. Summary counts
    // stay complete.
    UPROPERTY(BlueprintReadOnly)
    TArray<FTABasePassComponentDetail> Details;

    // Total UMeshComponent instances found by the full scan.
    UPROPERTY(BlueprintReadOnly)
    int32 ComponentsScanned = 0;

    // True when the component count exceeded
    // MaxBasePassDetailsHardLimit (32): details cannot
    // represent every component. Summary counts stay complete.
    UPROPERTY(BlueprintReadOnly)
    bool ComponentDetailsTruncated = false;

    // True when any candidate bucket exceeded its entry cap
    // (20): some eligible components were dropped from that
    // bucket.
    UPROPERTY(BlueprintReadOnly)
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

    UPROPERTY(BlueprintReadOnly)
    FString LevelPackage;

    UPROPERTY(BlueprintReadOnly)
    FString WorldName;

    UPROPERTY(BlueprintReadOnly)
    bool NaniteEnabled = false;

    UPROPERTY(BlueprintReadOnly)
    bool VirtualShadowMapsEnabled = false;

    UPROPERTY(BlueprintReadOnly)
    FString FeatureLevel;

    UPROPERTY(BlueprintReadOnly)
    FString ShaderPlatform;
};


USTRUCT(BlueprintType)
struct FTATranslucencyMaterialInfo
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    int32 SlotIndex = 0;

    UPROPERTY(BlueprintReadOnly)
    FString MaterialName;

    // Base UMaterial's MaterialDomain property, raw enum name
    // (e.g. "MD_Surface") — same口径 as GetMaterialRenderInfo()
    // and the BasePass tool. "" when unresolvable; never guessed.
    UPROPERTY(BlueprintReadOnly)
    FString MaterialDomain;

    // Value-based domain check result (enum comparison, never a
    // localized-string comparison).
    UPROPERTY(BlueprintReadOnly)
    bool IsSurface = false;

    // "Opaque" | "Masked" | "Translucent" | "Additive" | ...
    // (shared TAMaterialPrivate::GetBlendModeString).
    UPROPERTY(BlueprintReadOnly)
    FString BlendMode;

    // UE IsTranslucentBlendMode() of the slot's effective blend
    // mode (translucent family, not only BLEND_Translucent).
    UPROPERTY(BlueprintReadOnly)
    bool IsTranslucentBlendMode = false;

    UPROPERTY(BlueprintReadOnly)
    bool TwoSided = false;

    UPROPERTY(BlueprintReadOnly)
    bool UsesWorldPositionOffset = false;

    // GetShadingModels().HasShadingModel(MSM_SingleLayerWater).
    // null when the material cannot be queried. SingleLayerWater
    // does NOT by itself make a slot translucent.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean HasSingleLayerWaterShadingModel;

    // Base UMaterial's TranslucencyPass property, raw enum name
    // (e.g. "MTP_BeforeDOF"). "" when the base material cannot
    // be resolved. Only meaningful for translucent slots.
    UPROPERTY(BlueprintReadOnly)
    FString TranslucencyPass;

    // Base UMaterial's bDisableDepthTest bit. null when the base
    // material cannot be resolved. Configuration fact only.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean DisableDepthTest;
};


USTRUCT(BlueprintType)
struct FTATranslucencyMaterialFeatures
{
    GENERATED_BODY()

    // Aggregated over the component's enumerated material slots.

    UPROPERTY(BlueprintReadOnly)
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 SurfaceMaterialCount = 0;

    // Surface domain + IsTranslucentBlendMode == true.
    UPROPERTY(BlueprintReadOnly)
    int32 SurfaceTranslucentMaterialCount = 0;

    // Surface domain + Opaque or Masked blend mode.
    UPROPERTY(BlueprintReadOnly)
    int32 SurfaceOpaqueOrMaskedMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    bool AnySurfaceTranslucent = false;

    UPROPERTY(BlueprintReadOnly)
    bool AnyOpaqueOrMaskedSurface = false;

    // TwoSided / WPO of the TRANSLUCENT SLOT itself, never an
    // opaque slot of the same component.
    UPROPERTY(BlueprintReadOnly)
    bool AnyTwoSidedTranslucent = false;

    UPROPERTY(BlueprintReadOnly)
    bool AnyWPOTranslucent = false;

    // null when no material slot could be queried at all.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean AnySingleLayerWater;

    // null when no translucent slot could be queried at all;
    // otherwise true iff a translucent slot has bDisableDepthTest.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean AnyDisableDepthTestTranslucent;

    // Exact blend-mode strings of translucent-family slots
    // (deduplicated, deterministic order).
    UPROPERTY(BlueprintReadOnly)
    TArray<FString> TranslucentBlendModes;

    // Resolved translucency-pass raw enum names of translucent
    // slots (deduplicated, deterministic order).
    UPROPERTY(BlueprintReadOnly)
    TArray<FString> TranslucencyPasses;

    // Exact UE blend-mode-enum flags for translucent-family
    // slots (enum comparison only, never material names).
    UPROPERTY(BlueprintReadOnly)
    bool AnyAdditive = false;

    UPROPERTY(BlueprintReadOnly)
    bool AnyModulate = false;

    UPROPERTY(BlueprintReadOnly)
    bool AnyAlphaComposite = false;

    UPROPERTY(BlueprintReadOnly)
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
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean ConfiguredTranslucencyCandidate;

    UPROPERTY(BlueprintReadOnly)
    bool HasSurfaceTranslucentMaterial = false;

    UPROPERTY(BlueprintReadOnly)
    bool HasSurfaceOpaqueOrMaskedMaterial = false;

    // Surface translucent slots and NO Surface opaque/masked
    // slots.
    UPROPERTY(BlueprintReadOnly)
    bool IsTranslucentOnly = false;

    // Both Surface translucent and Surface opaque/masked slots.
    // Does NOT mean one draw belongs to two passes.
    UPROPERTY(BlueprintReadOnly)
    bool IsMixedSurface = false;

    // Deterministic human-readable gate explanation.
    UPROPERTY(BlueprintReadOnly)
    TArray<FString> Basis;
};


USTRUCT(BlueprintType)
struct FTATranslucencyLodInfo
{
    GENERATED_BODY()

    // Asset LOD 0 triangle count (same口径 as the BasePass
    // tool). null when no static mesh asset or no render data.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 Lod0TriangleCount;

    // StaticMesh->GetNumLODs(). null for non-static-mesh.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 LodCount;

    // UStaticMeshComponent::ForcedLodModel (0 = auto-select).
    // null for non-static-mesh components.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 ForcedLod;

    // UStaticMeshComponent::MinLOD. null for non-static-mesh.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 MinLod;

    // Always null: current-frame selected LOD is NOT measured.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 CurrentFrameLod;
};


USTRUCT(BlueprintType)
struct FTATranslucencyComponentDetail
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly)
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentClass;

    // "LandscapeGrass" | "Foliage" | "PCGProceduralISM" |
    // "HISM" | "ISM" | "SkeletalMesh" | "StaticMesh" |
    // "Niagara" | "OtherPrimitive". Most-derived, mutually
    // exclusive, class checks only.
    UPROPERTY(BlueprintReadOnly)
    FString ComponentCategory;

    UPROPERTY(BlueprintReadOnly)
    bool Registered = false;

    UPROPERTY(BlueprintReadOnly)
    bool Visible = false;

    // USceneComponent::bHiddenInGame. null when unavailable.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean HiddenInGame;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean RenderInMainPass;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean RenderInDepthPass;

    UPROPERTY(BlueprintReadOnly)
    bool CastShadow = false;

    // UPrimitiveComponent::TranslucencySortPriority. Ordering
    // configuration fact, NOT a GPU-cost score.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 TranslucencySortPriority;

    // "" when the component has no mesh asset / no mesh family.
    UPROPERTY(BlueprintReadOnly)
    FString MeshName;

    UPROPERTY(BlueprintReadOnly)
    FString MeshPath;

    UPROPERTY(BlueprintReadOnly)
    FString Mobility;

    // null when the component type has no such instance data.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 LogicalInstanceCount;

    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 RenderInstanceCount;

    // PCGProceduralISM only; null otherwise.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 ProceduralInstanceCount;

    // Display-ordering value only (procedural -> render ->
    // logical precedence, first non-null). NOT a performance
    // ranking.
    UPROPERTY(BlueprintReadOnly)
    int32 InstanceRankingValue = 0;

    UPROPERTY(BlueprintReadOnly)
    FString InstanceRankingSource;

    UPROPERTY(BlueprintReadOnly)
    FVector BoundsSizeMeters = FVector::ZeroVector;

    // Asset configuration only; null = unknown (no Nanite-
    // capable semantics), NOT "non-Nanite".
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean NaniteConfigured;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean HasValidNaniteData;

    UPROPERTY(BlueprintReadOnly)
    FTATranslucencyLodInfo Lod;

    UPROPERTY(BlueprintReadOnly)
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyMaterialInfo> Materials;

    UPROPERTY(BlueprintReadOnly)
    FTATranslucencyMaterialFeatures MaterialFeatures;

    UPROPERTY(BlueprintReadOnly)
    FTATranslucencyRelevance TranslucencyRelevance;
};


USTRUCT(BlueprintType)
struct FTATranslucencyBucketEntry
{
    GENERATED_BODY()

    // Compressed bucket entry: full detail lives in details.

    UPROPERTY(BlueprintReadOnly)
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentCategory;

    UPROPERTY(BlueprintReadOnly)
    FString MeshName;

    UPROPERTY(BlueprintReadOnly)
    bool Visible = false;

    UPROPERTY(BlueprintReadOnly)
    bool Registered = false;

    UPROPERTY(BlueprintReadOnly)
    bool CastShadow = false;

    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 TranslucencySortPriority;

    UPROPERTY(BlueprintReadOnly)
    int32 InstanceRankingValue = 0;

    UPROPERTY(BlueprintReadOnly)
    FString InstanceRankingSource;

    UPROPERTY(BlueprintReadOnly)
    FVector BoundsSizeMeters = FVector::ZeroVector;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean NaniteConfigured;

    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 Lod0TriangleCount;

    UPROPERTY(BlueprintReadOnly)
    int32 MaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly)
    FTATranslucencyMaterialFeatures MaterialFeatures;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean ConfiguredTranslucencyCandidate;
};


USTRUCT(BlueprintType)
struct FTATranslucencyCandidateBuckets
{
    GENERATED_BODY()

    // Each bucket is capped at 20 entries. A component may
    // appear in multiple buckets. Bucket ordering is
    // deterministic, NOT a performance ranking.

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> TopByInstanceCount;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> TopByLOD0TriangleCount;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> TopByBoundsSize;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> TopByMaterialSlotCount;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> ConfiguredTranslucencyCandidates;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> TranslucentOnlyComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> MixedOpaqueOrMaskedAndTranslucentComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> TwoSidedTranslucentComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> WpoTranslucentComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> ShadowCastingTranslucentComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> NonZeroTranslucencySortPriorityComponents;

    // Exact blend-mode buckets (IsTranslucentBlendMode family).
    // Classification uses the actual UE blend mode enum only,
    // never material names.
    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> AdditiveComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> ModulateComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> AlphaCompositeComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> AlphaHoldoutComponents;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBucketEntry> DisableDepthTestTranslucentComponents;
};


USTRUCT(BlueprintType)
struct FTATranslucencyBreakdownEntry
{
    GENERATED_BODY()

    // Generic breakdown row used for both blendModeBreakdown
    // (Name = blend-mode string) and translucencyPassBreakdown
    // (Name = translucency-pass raw enum name).

    UPROPERTY(BlueprintReadOnly)
    FString Name;

    // Number of components with at least one material of this
    // blend mode / pass (a component counts once per mode).
    UPROPERTY(BlueprintReadOnly)
    int32 ComponentCount = 0;

    // Number of material SLOTS of this blend mode / pass.
    UPROPERTY(BlueprintReadOnly)
    int32 MaterialSlotCount = 0;
};


USTRUCT(BlueprintType)
struct FTATranslucencyRejectionBreakdown
{
    GENERATED_BODY()

    // Counted over the FULL scan. Reasons overlap by design
    // (e.g. a component can be both not visible and have no
    // Surface translucent material); never summed.

    UPROPERTY(BlueprintReadOnly)
    int32 NotRegistered = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 NotVisible = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 NoSurfaceTranslucentMaterial = 0;
};


USTRUCT(BlueprintType)
struct FTATranslucencyCoverage
{
    GENERATED_BODY()

    // "loaded_scene_UPrimitiveComponent".
    UPROPERTY(BlueprintReadOnly)
    FString PrimitiveScanScope;

    // "verified" | "partial".
    UPROPERTY(BlueprintReadOnly)
    FString MaterialCoverageStatus;

    // "verified" | "partial" (partial when Niagara
    // renderer-level material coverage is unresolved).
    UPROPERTY(BlueprintReadOnly)
    FString NiagaraMaterialCoverageStatus;

    UPROPERTY(BlueprintReadOnly)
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
    UPROPERTY(BlueprintReadOnly)
    int32 ScannedPrimitiveComponentCount = 0;

    // Scanned primitives with at least one valid enumerated
    // material.
    UPROPERTY(BlueprintReadOnly)
    int32 MaterialBearingPrimitiveCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 ConfiguredTranslucencyCandidateCount = 0;

    // Mutually exclusive categories; their sum equals
    // scannedRenderablePrimitiveCount.
    UPROPERTY(BlueprintReadOnly)
    int32 StaticMeshComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 IsmComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 HismComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 FoliageComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 LandscapeGrassComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 PcgProceduralISMComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 SkeletalMeshComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 NiagaraComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 OtherPrimitiveComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 SurfaceTranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TranslucentOnlyComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 MixedOpaqueOrMaskedAndTranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TwoSidedTranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 WpoTranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 ShadowCastingTranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 SingleLayerWaterComponentCount = 0;

    // Total Surface + IsTranslucentBlendMode material slots in
    // the full scan.
    UPROPERTY(BlueprintReadOnly)
    int32 SurfaceTranslucentMaterialSlotCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 NonZeroTranslucencySortPriorityComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 DisableDepthTestTranslucentComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 UniqueMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 UniqueMeshCount = 0;

    // The three instance families are never summed.
    UPROPERTY(BlueprintReadOnly)
    int64 TotalLogicalInstances = 0;

    UPROPERTY(BlueprintReadOnly)
    int64 TotalRenderInstances = 0;

    UPROPERTY(BlueprintReadOnly)
    int64 TotalProceduralInstances = 0;

    // Scope label for BlendModeBreakdown:
    // "all_resolved_material_slots_all_domains".
    UPROPERTY(BlueprintReadOnly)
    FString BlendModeBreakdownScope;

    // Sorted deterministically by Name.
    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBreakdownEntry> BlendModeBreakdown;

    // Surface (MD_Surface) + IsTranslucentBlendMode slots only,
    // by actual UE blend mode. Sorted deterministically by Name.
    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBreakdownEntry>
        SurfaceTranslucentBlendModeBreakdown;

    // Scope label for TranslucencyPassBreakdown:
    // "surface_translucent_material_slots".
    UPROPERTY(BlueprintReadOnly)
    FString TranslucencyPassBreakdownScope;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyBreakdownEntry> TranslucencyPassBreakdown;

    // Surface translucent slots whose base UMaterial could not
    // be resolved (translucency pass unknown). Invariant:
    // known pass slots + unknown slots ==
    // surfaceTranslucentMaterialSlotCount.
    UPROPERTY(BlueprintReadOnly)
    int32 TranslucencyPassUnknownMaterialSlotCount = 0;

    // Rejection reasons can overlap: do not sum the three into a
    // population count.
    UPROPERTY(BlueprintReadOnly)
    FTATranslucencyRejectionBreakdown
        TranslucencyCandidateRejectionBreakdown;
};


USTRUCT(BlueprintType)
struct FTATranslucencySemantics
{
    GENERATED_BODY()

    // Each string ends with what the value does NOT prove.

    UPROPERTY(BlueprintReadOnly)
    FString TranslucencyCandidate;

    UPROPERTY(BlueprintReadOnly)
    FString CurrentFrameVisibility;

    UPROPERTY(BlueprintReadOnly)
    FString Material;

    UPROPERTY(BlueprintReadOnly)
    FString BlendMode;

    UPROPERTY(BlueprintReadOnly)
    FString TwoSided;

    UPROPERTY(BlueprintReadOnly)
    FString Wpo;

    UPROPERTY(BlueprintReadOnly)
    FString SortPriority;

    UPROPERTY(BlueprintReadOnly)
    FString Lod;

    UPROPERTY(BlueprintReadOnly)
    FString Lod0Triangles;

    UPROPERTY(BlueprintReadOnly)
    FString InstanceCount;

    UPROPERTY(BlueprintReadOnly)
    FString Bounds;

    UPROPERTY(BlueprintReadOnly)
    FString Nanite;

    UPROPERTY(BlueprintReadOnly)
    FString SingleLayerWater;

    UPROPERTY(BlueprintReadOnly)
    FString Bucket;

    UPROPERTY(BlueprintReadOnly)
    FString PrimitiveScanScope;

    UPROPERTY(BlueprintReadOnly)
    FString MaterialBearingPopulation;

    UPROPERTY(BlueprintReadOnly)
    FString BlendModeBreakdown;

    UPROPERTY(BlueprintReadOnly)
    FString SurfaceTranslucentBlendModeBreakdown;

    UPROPERTY(BlueprintReadOnly)
    FString TranslucencyPassBreakdown;

    UPROPERTY(BlueprintReadOnly)
    FString Coverage;
};


USTRUCT(BlueprintType)
struct FTATranslucencyComponents
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    TArray<FTATranslucencyComponentDetail> Details;
};


USTRUCT(BlueprintType)
struct FTATranslucencyRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly)
    FString Message;

    UPROPERTY(BlueprintReadOnly)
    int32 SchemaVersion = 2;

    UPROPERTY(BlueprintReadOnly)
    FTATranslucencyRenderContext Context;

    UPROPERTY(BlueprintReadOnly)
    FTATranslucencyRenderSummary Summary;

    UPROPERTY(BlueprintReadOnly)
    FTATranslucencyCoverage Coverage;

    UPROPERTY(BlueprintReadOnly)
    FTATranslucencyComponents Components;

    UPROPERTY(BlueprintReadOnly)
    FTATranslucencyCandidateBuckets CandidateBuckets;

    UPROPERTY(BlueprintReadOnly)
    FTATranslucencySemantics Semantics;

    // Non-fatal warning strings, e.g.
    // "TRANSLUCENCY_MESH_QUERY_FAILED: ...".
    UPROPERTY(BlueprintReadOnly)
    TArray<FString> Warnings;

    UPROPERTY(BlueprintReadOnly)
    int32 ComponentsScanned = 0;

    // True when the scanned component count exceeded the
    // details hard cap (32). Summary counts stay complete.
    UPROPERTY(BlueprintReadOnly)
    bool ComponentDetailsTruncated = false;

    // True when any candidate bucket exceeded its entry cap
    // (20).
    UPROPERTY(BlueprintReadOnly)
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

    UPROPERTY(BlueprintReadOnly)
    FString LevelPackage;

    UPROPERTY(BlueprintReadOnly)
    FString WorldName;

    UPROPERTY(BlueprintReadOnly)
    FString FeatureLevel;

    UPROPERTY(BlueprintReadOnly)
    FString ShaderPlatform;
};


USTRUCT(BlueprintType)
struct FTAPostProcessCoverage
{
    GENERATED_BODY()

    // "verified" | "partial" | "verified_configuration".
    UPROPERTY(BlueprintReadOnly)
    FString VolumeCoverageStatus;

    UPROPERTY(BlueprintReadOnly)
    FString CameraPostProcessCoverageStatus;

    UPROPERTY(BlueprintReadOnly)
    FString WeightedBlendableCoverageStatus;

    // Always false until a deterministic shared capture-camera
    // identity exists. Never guessed from the selected camera /
    // first camera actor / PlayerCameraManager.
    UPROPERTY(BlueprintReadOnly)
    bool CurrentCaptureCameraKnown = false;

    UPROPERTY(BlueprintReadOnly)
    TArray<FString> Notes;
};


USTRUCT(BlueprintType)
struct FTAPostProcessOverrideEntry
{
    GENERATED_BODY()

    // Whitelisted FPostProcessSettings field name (e.g.
    // "BloomIntensity"). Only entries whose bOverride_* bit is
    // set are listed.
    UPROPERTY(BlueprintReadOnly)
    FString Name;

    // Serialized value (float / enum raw name / vector string).
    // Configuration fact, never a cost value.
    UPROPERTY(BlueprintReadOnly)
    FString Value;

    UPROPERTY(BlueprintReadOnly)
    FString Category;
};


USTRUCT(BlueprintType)
struct FTAPostProcessSettingsFacts
{
    GENERATED_BODY()

    // Number of whitelisted fields with bOverride_* == true in
    // this source. NOT an effect count, pass count or GPU-cost
    // score.
    UPROPERTY(BlueprintReadOnly)
    int32 OverrideCount = 0;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessOverrideEntry> Overrides;

    // Deduplicated category names, deterministic order.
    UPROPERTY(BlueprintReadOnly)
    TArray<FString> OverrideCategories;
};


USTRUCT(BlueprintType)
struct FTAPostProcessBlendableEntry
{
    GENERATED_BODY()

    // Blend weight configuration fact; not GPU cost / pixel
    // coverage / shader complexity.
    UPROPERTY(BlueprintReadOnly)
    float Weight = 0.0f;

    UPROPERTY(BlueprintReadOnly)
    FString ObjectName;

    UPROPERTY(BlueprintReadOnly)
    FString ObjectClass;

    UPROPERTY(BlueprintReadOnly)
    bool IsMaterialInterface = false;

    // "" when the object is not a material interface.
    UPROPERTY(BlueprintReadOnly)
    FString MaterialName;

    UPROPERTY(BlueprintReadOnly)
    FString MaterialPath;

    // Raw enum name (e.g. "MD_PostProcess"); "" when not a
    // material or unresolvable. Never guessed.
    UPROPERTY(BlueprintReadOnly)
    FString MaterialDomain;

    // null when the object is not a material interface.
    // MD_PostProcess == true only via the enum value, never via
    // the material name.
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean IsPostProcessMaterial;

    // Raw EBlendableLocation enum name (e.g.
    // "BL_SceneColorAfterDOF"); "" when not a material or
    // unresolvable.
    UPROPERTY(BlueprintReadOnly)
    FString PostProcessLocation;

    // Material blendable priority (verified UE 5.8.1
    // UMaterialInterface::GetBlendablePriority); null when not a
    // material.
    UPROPERTY(BlueprintReadOnly)
    FTANullableInt32 BlendablePriority;
};


USTRUCT(BlueprintType)
struct FTAPostProcessSourceDetail
{
    GENERATED_BODY()

    // "PostProcessVolume" | "CameraComponent" |
    // "OtherPostProcessSource".
    UPROPERTY(BlueprintReadOnly)
    FString SourceType;

    UPROPERTY(BlueprintReadOnly)
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly)
    FString ActorClass;

    // "" for volume sources (no component identity).
    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentClass;

    UPROPERTY(BlueprintReadOnly)
    bool Enabled = false;

    // null for camera sources (volume-specific fact).
    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean Unbound;

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 Priority;

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 BlendRadius;

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 BlendWeight;

    // null for volume sources (camera-specific fact).
    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 CameraPostProcessBlendWeight;

    // Always "unknown" without a deterministic capture-camera
    // identity.
    UPROPERTY(BlueprintReadOnly)
    FString CurrentCaptureApplicability;

    UPROPERTY(BlueprintReadOnly)
    FTAPostProcessSettingsFacts SettingsFacts;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessBlendableEntry> WeightedBlendables;

    UPROPERTY(BlueprintReadOnly)
    int32 WeightedBlendableCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 PostProcessMaterialCount = 0;
};


USTRUCT(BlueprintType)
struct FTAPostProcessBucketEntry
{
    GENERATED_BODY()

    // Compact bucket entry: full detail lives in details.

    UPROPERTY(BlueprintReadOnly)
    FString SourceType;

    UPROPERTY(BlueprintReadOnly)
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    UPROPERTY(BlueprintReadOnly)
    bool Enabled = false;

    UPROPERTY(BlueprintReadOnly)
    FTANullableBoolean Unbound;

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 Priority;

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 BlendRadius;

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 BlendWeight;

    UPROPERTY(BlueprintReadOnly)
    FTANullableFloat32 CameraPostProcessBlendWeight;

    UPROPERTY(BlueprintReadOnly)
    int32 OverrideCount = 0;

    UPROPERTY(BlueprintReadOnly)
    TArray<FString> OverrideCategories;

    UPROPERTY(BlueprintReadOnly)
    int32 WeightedBlendableCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 PostProcessMaterialCount = 0;

    UPROPERTY(BlueprintReadOnly)
    FString CurrentCaptureApplicability;
};


USTRUCT(BlueprintType)
struct FTAPostProcessCandidateBuckets
{
    GENERATED_BODY()

    // Each bucket is capped at 20 entries. Bucket ordering is
    // deterministic, NOT a performance ranking.

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessBucketEntry> UnboundPostProcessVolumes;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessBucketEntry> BoundedPostProcessVolumes;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessBucketEntry> NonZeroPriorityVolumes;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessBucketEntry> NonDefaultBlendWeightVolumes;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessBucketEntry> CameraPostProcessSources;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessBucketEntry> SourcesWithOverrides;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessBucketEntry> TopByOverrideCount;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessBucketEntry> SourcesWithWeightedBlendables;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessBucketEntry> PostProcessMaterialSources;

    UPROPERTY(BlueprintReadOnly)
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

    UPROPERTY(BlueprintReadOnly)
    FString Name;

    // A source counts once per category / location.
    UPROPERTY(BlueprintReadOnly)
    int32 SourceCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 EntryCount = 0;
};


USTRUCT(BlueprintType)
struct FTAPostProcessRenderSummary
{
    GENERATED_BODY()

    // All counters below are based on the FULL loaded-scene
    // scan, never on the truncated buckets or details.

    UPROPERTY(BlueprintReadOnly)
    int32 PostProcessVolumeCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 EnabledPostProcessVolumeCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 DisabledPostProcessVolumeCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 UnboundPostProcessVolumeCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 BoundedPostProcessVolumeCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 CameraComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 CameraWithNonZeroPostProcessBlendWeightCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 SettingsSourceCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 SettingsSourceWithOverridesCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 TotalSupportedOverrideCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 WeightedBlendableEntryCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 NonZeroWeightedBlendableEntryCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 PostProcessMaterialEntryCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 OtherBlendableEntryCount = 0;

    UPROPERTY(BlueprintReadOnly)
    int32 UniquePostProcessMaterialCount = 0;

    // Sorted deterministically by Name.
    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessBreakdownEntry> OverrideCategoryBreakdown;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessBreakdownEntry> PostProcessLocationBreakdown;
};


USTRUCT(BlueprintType)
struct FTAPostProcessSemantics
{
    GENERATED_BODY()

    // Each string ends with what the value does NOT prove.

    UPROPERTY(BlueprintReadOnly)
    FString PostProcessSource;

    UPROPERTY(BlueprintReadOnly)
    FString Volume;

    UPROPERTY(BlueprintReadOnly)
    FString Camera;

    UPROPERTY(BlueprintReadOnly)
    FString Override;

    UPROPERTY(BlueprintReadOnly)
    FString OverrideCount;

    UPROPERTY(BlueprintReadOnly)
    FString WeightedBlendable;

    UPROPERTY(BlueprintReadOnly)
    FString PostProcessMaterial;

    UPROPERTY(BlueprintReadOnly)
    FString Priority;

    UPROPERTY(BlueprintReadOnly)
    FString Bucket;
};


USTRUCT(BlueprintType)
struct FTAPostProcessSources
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAPostProcessSourceDetail> Details;
};


USTRUCT(BlueprintType)
struct FTAPostProcessRenderResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly)
    FString Message;

    UPROPERTY(BlueprintReadOnly)
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly)
    FTAPostProcessRenderContext Context;

    UPROPERTY(BlueprintReadOnly)
    FTAPostProcessCoverage Coverage;

    UPROPERTY(BlueprintReadOnly)
    FTAPostProcessRenderSummary Summary;

    UPROPERTY(BlueprintReadOnly)
    FTAPostProcessSources Sources;

    UPROPERTY(BlueprintReadOnly)
    FTAPostProcessCandidateBuckets CandidateBuckets;

    UPROPERTY(BlueprintReadOnly)
    FTAPostProcessSemantics Semantics;

    // Non-fatal warning strings, e.g.
    // "POSTPROCESS_VOLUME_QUERY_FAILED: ...".
    UPROPERTY(BlueprintReadOnly)
    TArray<FString> Warnings;

    UPROPERTY(BlueprintReadOnly)
    int32 SourcesScanned = 0;

    // True when the scanned source count exceeded the details
    // hard cap (32). Summary counts stay complete.
    UPROPERTY(BlueprintReadOnly)
    bool SourceDetailsTruncated = false;

    // True when any candidate bucket exceeded its entry cap
    // (20).
    UPROPERTY(BlueprintReadOnly)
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