import { DeskSkeleton, Skeleton } from "@/components/ui/primitives";

export default function AppRouteLoading() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading workspace">
      <div className="h-0.5 w-full overflow-hidden rounded-full bg-muted">
        <div className="ct-progress-bar h-full w-2/5 rounded-full bg-primary" />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-4">
        <div className="space-y-2">
          <Skeleton className="h-6 w-40" />
          <Skeleton className="h-4 w-72 max-w-full" />
        </div>
        <div className="flex gap-2">
          <Skeleton className="h-10 w-24 rounded-[10px]" />
          <Skeleton className="h-10 w-36 rounded-[10px]" />
        </div>
      </div>
      <DeskSkeleton />
    </div>
  );
}
