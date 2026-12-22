import type { TaxonomyTreeNode } from "@/entities/taxonomy/types/taxonomy";

const MAX_NODES_IN_VIEW = 40; // a larger graph cannot be read as a whole

export function getTreeStats(node: TaxonomyTreeNode): { count: number; maxDepth: number } {
  let count = 1;
  let maxDepth = 1;

  for (const child of node.children) {
    const childStats = getTreeStats(child);
    count += childStats.count;
    maxDepth = Math.max(maxDepth, childStats.maxDepth + 1);
  }

  return { count, maxDepth };
}

/** One large tree is shown branch by branch, everything else as it is. */
export function getTreeBranches(roots: TaxonomyTreeNode[]): TaxonomyTreeNode[] {
  const isLargeTree = roots.length === 1 && getTreeStats(roots[0]).count > MAX_NODES_IN_VIEW;
  return isLargeTree ? roots[0].children : roots;
}
