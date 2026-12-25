#pragma once

#include "CoreMinimal.h"
#include "ToolsetRegistry/ToolsetDefinition.h"
#include "TAObjectAttributionToolset.generated.h"

// 单个 PrimitiveComponent 的结构化归属（只读）：Actor -> Component -> Primitive -> Mesh -> Materials。
// 这是 STRUCTURAL 映射（谁用什么 Mesh/Material + 稳定身份），不是 GPU draw 级的 VERIFIED 关联。
// ScenePrimitiveId / DrawPrimitiveId 属于 RenderThread 概念，本工具（GameThread）不伪造，标记为 UNKNOWN。
USTRUCT(BlueprintType)
struct FTAComponentAttributionEntry
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString ActorName;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString ActorClass;

    // 编辑器中 Actor 的 Label（可重名），用于区分同名 Actor。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString ActorLabel;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString ComponentName;

    // 组件完整对象路径（如 /Game/Levels/0828.0828:PersistentLevel.StaticMeshActor_3.StaticMeshComponent_0）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString ComponentPath;

    // 稳定 PrimitiveComponentId（GameThread 可获取）。RenderThread 的
    // FPrimitiveSceneInfo::PrimitiveComponentId 与此同源，是 Draw->Actor 关联的前提。
    // 未注册到场景时（PrimIDValue==0）为 "UNKNOWN"。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString PrimitiveComponentId;

    // StaticMesh 资产路径（"" 表示非静态网格组件，如水体/程序化）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString MeshPath;

    // Mesh 默认材质（资产材质槽，按槽位顺序）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    TArray<FString> DefaultMaterialPaths;

    // 组件覆盖材质（Component OverrideMaterials，按槽位顺序）。与 DefaultMaterialPaths
    // 区分：覆盖材质是运行时实例行为，默认材质是资产行为。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    TArray<FString> OverrideMaterialPaths;

    // 材质槽数量（GetNumMaterials）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    int32 MaterialSlotCount = 0;

    // LOD 数量；0 表示无法获取。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    int32 LodCount = 0;

    // 每个 LOD 的 Section 数量（GetNumSections(LOD)）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    TArray<int32> SectionsByLod;

    // 组件是否配置 Nanite（来自 StaticMesh 资产，非运行时实例）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    bool bNaniteConfigured = false;

    // 实例化组件（ISM/HISM）的实例数；非实例化组件为 1。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    int32 InstanceCount = 1;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    bool bIsInstanced = false;

    // 实例范围（ISM/HISM 的 instance index 区间 [0, InstanceCount-1]；非实例化为 [0,0]）。
    // 用于共享 Draw 时区分「多个实例参与同一个 Draw」的独占/共享成本判定。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    int32 InstanceRangeMin = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    int32 InstanceRangeMax = 0;

    // RenderThread 专属字段，本工具不伪造：
    // ScenePrimitiveId / DrawPrimitiveId / InstanceSceneDataOffset 一律 UNKNOWN。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString ScenePrimitiveId = TEXT("UNKNOWN");

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString DrawPrimitiveId = TEXT("UNKNOWN");
};

USTRUCT(BlueprintType)
struct FTAObjectAttributionResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString Message;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    int32 SchemaVersion = 2;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString WorldPackageName;

    // 本次结构映射快照的唯一标识（CaptureId，时间戳+随机后缀），用于跨 Capture 身份校验。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString CaptureId;

    // RenderThread 帧号：GameThread 本工具无法安全获取，标记 UNKNOWN。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString FrameId = TEXT("UNKNOWN");

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    int32 PrimitiveComponentCount = 0;

    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    TArray<FTAComponentAttributionEntry> Entries;

    // 说明：本工具是 STRUCTURAL 映射，不含 Draw->Actor 的 VERIFIED 关联；Draw 级关联需要
    // Renderer 侧 Draw Event 打标（引擎补丁，本工具不包含）。
    UPROPERTY(BlueprintReadOnly, Category="UEPerfAgent|ObjectAttribution")
    FString AttributionLevel = TEXT("STRUCTURAL");
};

// 只读对象归属工具（Stage22 对象级归因，STRUCTURAL 映射层；Stage27 扩展稳定身份字段）。
// 该工具不修改渲染、不修改资产，只枚举场景结构。
UCLASS(BlueprintType, Hidden)
class TAAGENTTOOLS_API UTAObjectAttributionToolset : public UToolsetDefinition
{
    GENERATED_BODY()

public:
    // 枚举当前 Editor world 中所有 PrimitiveComponent 的 Actor/Component/Primitive/Mesh/Material 映射。
    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|ObjectAttribution",
        meta=(AICallable)
    )
    static FTAObjectAttributionResult GetPrimitiveComponentMapping();
};
