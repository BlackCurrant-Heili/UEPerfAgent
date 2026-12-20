#include "TAObjectAttributionToolset.h"

#include "Editor.h"
#include "Engine/World.h"
#include "EngineUtils.h"

#include "Components/PrimitiveComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Components/InstancedStaticMeshComponent.h"

#include "Engine/StaticMesh.h"
#include "Materials/MaterialInterface.h"

namespace TAObjectAttributionPrivate
{
    static void CollectMaterialPaths(
        UPrimitiveComponent* Component,
        UStaticMesh* Mesh,
        TArray<FString>& OutMaterialPaths)
    {
        // 组件覆盖材质优先；否则回退到 StaticMesh 资产的材质槽。
        const int32 NumMaterials = Component->GetNumMaterials();
        for (int32 i = 0; i < NumMaterials; ++i)
        {
            UMaterialInterface* Material = Component->GetMaterial(i);
            if (Material && !Material->GetPathName().IsEmpty())
            {
                OutMaterialPaths.AddUnique(Material->GetPathName());
            }
        }
        if (Mesh)
        {
            const TArray<FStaticMaterial>& StaticMaterials = Mesh->GetStaticMaterials();
            for (const FStaticMaterial& SM : StaticMaterials)
            {
                if (SM.MaterialInterface)
                {
                    OutMaterialPaths.AddUnique(SM.MaterialInterface->GetPathName());
                }
            }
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
            Entry.ComponentName = Component->GetName();

            UStaticMeshComponent* SMC = Cast<UStaticMeshComponent>(Component);
            UStaticMesh* Mesh = SMC ? SMC->GetStaticMesh() : nullptr;
            if (Mesh)
            {
                Entry.MeshPath = Mesh->GetPathName();
                // Nanite 配置（资产级，非运行时实例）。
                Entry.bNaniteConfigured = Mesh->IsNaniteEnabled();
            }

            TAObjectAttributionPrivate::CollectMaterialPaths(Component, Mesh, Entry.MaterialPaths);

            if (UInstancedStaticMeshComponent* ISM = Cast<UInstancedStaticMeshComponent>(Component))
            {
                Entry.bIsInstanced = true;
                Entry.InstanceCount = ISM->GetInstanceCount();
            }

            Result.Entries.Add(MoveTemp(Entry));
            ++Result.PrimitiveComponentCount;
        }
    }

    Result.bSuccess = true;
    Result.Message = FString::Printf(TEXT("ok: %d primitive components"), Result.PrimitiveComponentCount);
    return Result;
}
