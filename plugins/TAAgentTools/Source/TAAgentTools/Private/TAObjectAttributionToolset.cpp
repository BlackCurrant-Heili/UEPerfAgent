#include "TAObjectAttributionToolset.h"

#include "Editor.h"
#include "Engine/World.h"
#include "EngineUtils.h"

#include "Components/PrimitiveComponent.h"
#include "Components/MeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Components/InstancedStaticMeshComponent.h"

#include "Engine/StaticMesh.h"
#include "Materials/MaterialInterface.h"
#include "Misc/Guid.h"

namespace TAObjectAttributionPrivate
{
    // 拆分「Mesh 默认材质」与「组件覆盖材质」：默认材质来自 StaticMesh 资产材质槽，
    // 覆盖材质来自组件的 OverrideMaterials（运行时实例行为）。二者不可混淆。
    static void CollectMaterialPaths(
        UPrimitiveComponent* Component,
        UStaticMesh* Mesh,
        TArray<FString>& OutDefaultPaths,
        TArray<FString>& OutOverridePaths)
    {
        if (Mesh)
        {
            const TArray<FStaticMaterial>& StaticMaterials = Mesh->GetStaticMaterials();
            for (const FStaticMaterial& SM : StaticMaterials)
            {
                if (SM.MaterialInterface && !SM.MaterialInterface->GetPathName().IsEmpty())
                {
                    OutDefaultPaths.AddUnique(SM.MaterialInterface->GetPathName());
                }
            }
        }

        // 组件覆盖材质（OverrideMaterials 位于 UMeshComponent，而非 UPrimitiveComponent）。
        if (UMeshComponent* MeshComponent = Cast<UMeshComponent>(Component))
        {
            for (const TObjectPtr<UMaterialInterface>& Override : MeshComponent->OverrideMaterials)
            {
                if (Override && !Override->GetPathName().IsEmpty())
                {
                    OutOverridePaths.AddUnique(Override->GetPathName());
                }
            }
        }
    }

    static void CollectMeshStructure(
        UStaticMeshComponent* SMC,
        UStaticMesh* Mesh,
        FTAComponentAttributionEntry& Entry)
    {
        if (!Mesh)
        {
            return;
        }
        Entry.MeshPath = Mesh->GetPathName();
        Entry.bNaniteConfigured = Mesh->IsNaniteEnabled();

        const TArray<FStaticMaterial>& StaticMaterials = Mesh->GetStaticMaterials();
        Entry.MaterialSlotCount = StaticMaterials.Num();

        Entry.LodCount = Mesh->GetNumLODs();
        Entry.SectionsByLod.Reset();
        for (int32 LOD = 0; LOD < Entry.LodCount; ++LOD)
        {
            Entry.SectionsByLod.Add(Mesh->GetNumSections(LOD));
        }
    }
}

FTAObjectAttributionResult UTAObjectAttributionToolset::GetPrimitiveComponentMapping()
{
    FTAObjectAttributionResult Result;

    if (!GEditor)
    {
        Result.Message = TEXT("GEditor is unavailable.");
        return Result;
    }

    UWorld* World = GEditor->GetEditorWorldContext(false).World();
    if (!World)
    {
        Result.Message = TEXT("no editor world.");
        return Result;
    }

    Result.WorldPackageName = World->GetOutermost() ? World->GetOutermost()->GetName() : TEXT("");
    Result.CaptureId = FGuid::NewGuid().ToString(EGuidFormats::DigitsWithHyphens);
    // FrameId 属于 RenderThread 帧号；GameThread 只读工具不伪造，保持 UNKNOWN。

    for (TActorIterator<AActor> ActorIt(World); ActorIt; ++ActorIt)
    {
        AActor* Actor = *ActorIt;
        if (!Actor)
        {
            continue;
        }
        TArray<UPrimitiveComponent*> PrimitiveComponents;
        Actor->GetComponents<UPrimitiveComponent>(PrimitiveComponents);
        for (UPrimitiveComponent* Component : PrimitiveComponents)
        {
            if (!Component)
            {
                continue;
            }
            FTAComponentAttributionEntry Entry;
            Entry.ActorName = Actor->GetName();
            Entry.ActorClass = Actor->GetClass() ? Actor->GetClass()->GetName() : TEXT("");
            Entry.ActorLabel = Actor->GetActorLabel();
            Entry.ComponentName = Component->GetName();
            Entry.ComponentPath = Component->GetPathName();

            FPrimitiveComponentId PrimitiveId = Component->GetPrimitiveSceneId();
            Entry.PrimitiveComponentId = PrimitiveId.IsValid()
                ? FString::Printf(TEXT("%u"), PrimitiveId.PrimIDValue)
                : TEXT("UNKNOWN");

            UStaticMeshComponent* SMC = Cast<UStaticMeshComponent>(Component);
            UStaticMesh* Mesh = SMC ? SMC->GetStaticMesh() : nullptr;
            TAObjectAttributionPrivate::CollectMeshStructure(SMC, Mesh, Entry);
            TAObjectAttributionPrivate::CollectMaterialPaths(
                Component, Mesh, Entry.DefaultMaterialPaths, Entry.OverrideMaterialPaths);

            if (UInstancedStaticMeshComponent* ISM = Cast<UInstancedStaticMeshComponent>(Component))
            {
                Entry.bIsInstanced = true;
                Entry.InstanceCount = ISM->GetInstanceCount();
                Entry.InstanceRangeMin = 0;
                Entry.InstanceRangeMax = FMath::Max(0, Entry.InstanceCount - 1);
            }
            else
            {
                Entry.InstanceRangeMin = 0;
                Entry.InstanceRangeMax = 0;
            }

            Result.Entries.Add(MoveTemp(Entry));
            ++Result.PrimitiveComponentCount;
        }
    }

    Result.bSuccess = true;
    Result.Message = FString::Printf(TEXT("ok: %d primitive components"), Result.PrimitiveComponentCount);
    return Result;
}
