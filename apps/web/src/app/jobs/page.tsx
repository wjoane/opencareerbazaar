import { Header } from "@/components/layout/header";
import { Footer } from "@/components/layout/footer";
import { Container } from "@/components/layout/container";
import { ClusterList } from "@/features/jobs/components/cluster-list";
import { HydrationBoundary, dehydrate } from "@tanstack/react-query";
import { makeQueryClient } from "@/lib/query-client";
import { searchClusters } from "@/features/jobs/api";
import { parseSearchParams, toApiRequest } from "@/features/jobs/filter-schema";

export const dynamic = "force-dynamic";

export default async function JobsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = await searchParams;
  const urlSp = new URLSearchParams();
  Object.entries(sp).forEach(([k, v]) => {
    if (typeof v === "string") urlSp.set(k, v);
    else if (Array.isArray(v)) urlSp.set(k, v.join(","));
  });

  let parsed;
  try {
    parsed = parseSearchParams(urlSp);
  } catch {
    parsed = {
      filters: {},
      sort: { field: "posted_at" as const, direction: "desc" as const },
      page: 1,
    };
  }

  const queryClient = makeQueryClient();
  try {
    await queryClient.prefetchQuery({
      queryKey: ["clusters", parsed],
      queryFn: () => searchClusters(toApiRequest(parsed, 20)),
    });
  } catch {
    /* tolerate prefetch failure — client will refetch */
  }

  return (
    <>
      <Header />
      <main className="flex-1">
        <Container className="pt-8 pb-2">
          <h1 className="text-2xl font-semibold">Latest jobs across portals</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Aggregated, deduplicated, and ranked by posting date.
          </p>
        </Container>
        <HydrationBoundary state={dehydrate(queryClient)}>
          <ClusterList />
        </HydrationBoundary>
      </main>
      <Footer />
    </>
  );
}
