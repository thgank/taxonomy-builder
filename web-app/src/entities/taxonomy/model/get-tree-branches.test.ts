import assert from "node:assert/strict";
import test from "node:test";

import type { TaxonomyTreeNode } from "@/entities/taxonomy/types/taxonomy";

import { getTreeBranches, getTreeStats } from "./get-tree-branches";

function node(label: string, children: TaxonomyTreeNode[] = []): TaxonomyTreeNode {
  return { conceptId: label, label, score: 0.5, children };
}

function nodes(count: number) {
  return Array.from({ length: count }, (_, index) => node(`leaf ${index}`));
}

test("getTreeStats counts nodes and levels", () => {
  assert.deepEqual(getTreeStats(node("dog")), { count: 1, maxDepth: 1 });
  assert.deepEqual(getTreeStats(node("animal", [node("dog", [node("puppy")]), node("cat")])), {
    count: 4,
    maxDepth: 3,
  });
});

test("one large tree is shown branch by branch", () => {
  const tree = node("entity", [node("animal", nodes(30)), node("place", nodes(30))]);

  assert.deepEqual(
    getTreeBranches([tree]).map(({ label }) => label),
    ["animal", "place"],
  );
});

test("a small tree and several trees are shown as they are", () => {
  const small = [node("vehicle", [node("car"), node("bus")])];
  const several = [node("animal", nodes(60)), node("place", nodes(60))];

  assert.equal(getTreeBranches(small), small);
  assert.equal(getTreeBranches(several), several);
  assert.deepEqual(getTreeBranches([]), []);
});
