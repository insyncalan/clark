// Row 1189 PR-D1: the Edit part of the Milestones template (store type milestones): the built-in's own Edit, the block with its edit tools.
import { MsBlock } from "../../components/MsBlock.jsx";

export function Edit({ section, tools }) {
  return <MsBlock place={`sec-${section.id}`} tools={tools} section={section} />;
}
