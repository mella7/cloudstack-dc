import { useCallback, useEffect } from "react";
import ReactFlow, {
  Background,
  BackgroundVariant,
  ConnectionMode,
  Controls,
  type Connection,
  type Edge,
  type OnEdgesChange,
  type OnNodesChange,
  useReactFlow,
  useStore,
} from "reactflow";
import "reactflow/dist/style.css";

import { canLink, type CanvasNode } from "../lib/topology";
import type { NodeKind } from "../types/topology";
import { plateTypes } from "./Plates";

export const DRAG_TYPE = "application/x-cloudstack-dc";

interface Props {
  nodes: CanvasNode[];
  edges: Edge[];
  /** Omit the editing callbacks for a read-only, live view. */
  onNodesChange?: OnNodesChange;
  onEdgesChange?: OnEdgesChange;
  onLink?: (a: string, b: string) => void;
  onDropPart?: (kind: NodeKind, position: { x: number; y: number }) => void;
  onSelect?: (id: string | null) => void;
}

const FIT = { padding: 0.25, maxZoom: 1.1 };

/** The live view shares its column with the run log, which opens and closes,
 * and its parts grow when live addresses and state arrive. Refit when either
 * the pane or a part changes size, so the drawing is never cut off. While
 * editing, the view is left where the user put it. */
function RefitOnResize() {
  const { fitView } = useReactFlow();
  const width = useStore((s) => s.width);
  const height = useStore((s) => s.height);
  const sizes = useStore((s) =>
    Array.from(s.nodeInternals.values())
      .map((n) => `${n.width ?? 0}x${n.height ?? 0}`)
      .join(","),
  );
  useEffect(() => {
    if (width && height) fitView(FIT);
  }, [width, height, sizes, fitView]);
  return null;
}

export default function Canvas({ nodes, edges, onNodesChange, onEdgesChange, onLink, onDropPart, onSelect }: Props) {
  const { screenToFlowPosition } = useReactFlow();
  const editable = Boolean(onLink);

  const kindOf = useCallback((id: string | null) => nodes.find((n) => n.id === id)?.data.kind ?? null, [nodes]);

  /** Runs while a cable is being dragged, so a socket that cannot take it
   * simply does not accept the drop. */
  const isValidConnection = useCallback(
    (c: Connection) => {
      const a = kindOf(c.source);
      const b = kindOf(c.target);
      if (!a || !b || c.source === c.target) return false;
      const linked = edges.some(
        (e) => (e.source === c.source && e.target === c.target) || (e.source === c.target && e.target === c.source),
      );
      return !linked && canLink(a, b);
    },
    [kindOf, edges],
  );

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={plateTypes}
      onNodesChange={onNodesChange}
      onEdgesChange={onEdgesChange}
      onConnect={(c) => c.source && c.target && onLink?.(c.source, c.target)}
      isValidConnection={isValidConnection}
      connectionMode={ConnectionMode.Loose}
      nodesDraggable={editable}
      nodesConnectable={editable}
      elementsSelectable={editable}
      deleteKeyCode={editable ? ["Backspace", "Delete"] : null}
      onSelectionChange={({ nodes: picked }) => onSelect?.(picked[0]?.id ?? null)}
      onDragOver={(e) => {
        if (!editable) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "move";
      }}
      onDrop={(e) => {
        const kind = e.dataTransfer.getData(DRAG_TYPE) as NodeKind;
        if (!kind || !onDropPart) return;
        e.preventDefault();
        onDropPart(kind, screenToFlowPosition({ x: e.clientX, y: e.clientY }));
      }}
      fitView
      fitViewOptions={FIT}
      minZoom={0.3}
      proOptions={{ hideAttribution: true }}
    >
      {/* Dot colour comes from the theme, see .react-flow__background in the CSS. */}
      <Background variant={BackgroundVariant.Dots} gap={24} size={1} />
      <Controls showInteractive={false} />
      {!editable && <RefitOnResize />}
    </ReactFlow>
  );
}
