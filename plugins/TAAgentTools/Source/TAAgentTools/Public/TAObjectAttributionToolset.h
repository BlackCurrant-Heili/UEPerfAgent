#pragma once

#include "CoreMinimal.h"
#include "ToolsetRegistry/ToolsetDefinition.h"
#include "TAObjectAttributionToolset.generated.h"

// 单个 PrimitiveComponent 的结构化归属（只读）：Actor -> Component -> Mesh -> Materials。
// 这是 STRUCTURAL 映射（谁用什么 Mesh/Material），不是 GPU draw 级的 VERIFIED 关联。
USTRUCT(BlueprintType)
struct FTAComponentAttributionEntry
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    FString ActorName;

    UPROPERTY(BlueprintReadOnly)
    FString ActorClass;

    UPROPERTY(BlueprintReadOnly)
    FString ComponentName;

    // StaticMesh 资产路径（"" 表示非静态网格组件，如水体/程序化）。
    UPROPERTY(BlueprintReadOnly)
    FString MeshPath;

    UPROPERTY(BlueprintReadOnly)
    TArray<FString> MaterialPaths;

    // 组件是否配置 Nanite（来自 StaticMesh 资产，非运行时实例）。
    UPROPERTY(BlueprintReadOnly)
    bool bNaniteConfigured = false;

    // 实例化组件（ISM/HISM）的实例数；非实例化组件为 1。
    UPROPERTY(BlueprintReadOnly)
    int32 InstanceCount = 1;

    UPROPERTY(BlueprintReadOnly)
    bool bIsInstanced = false;
};

USTRUCT(BlueprintType)
struct FTAObjectAttributionResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly)
    bool bSuccess = false;

    UPROPERTY(BlueprintReadOnly)
    FString Message;

    UPROPERTY(BlueprintReadOnly)
    int32 SchemaVersion = 1;

    UPROPERTY(BlueprintReadOnly)
    FString WorldPackageName;

    UPROPERTY(BlueprintReadOnly)
    int32 PrimitiveComponentCount = 0;

    UPROPERTY(BlueprintReadOnly)
    TArray<FTAComponentAttributionEntry> Entries;
};

// 只读对象归属工具（Stage22 对象级归因，STRUCTURAL 映射层）。
// 该工具不修改渲染、不修改资产，只枚举场景结构。
UCLASS(BlueprintType, Hidden)
class TAAGENTTOOLS_API UTAObjectAttributionToolset : public UToolsetDefinition
{
    GENERATED_BODY()

public:
    // 枚举当前 Editor world 中所有 PrimitiveComponent 的 Actor/Component/Mesh/Material 映射。
    UFUNCTION(
        BlueprintCallable,
        Category="TA Agent|ObjectAttribution",
        meta=(AICallable)
    )
    static FTAObjectAttributionResult GetPrimitiveComponentMapping();
};
