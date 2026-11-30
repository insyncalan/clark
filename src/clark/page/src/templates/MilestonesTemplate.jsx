// Row 1189 PR-D1: the Milestones section (store type milestones) as a library template. Its parts are the built-in's own: View draws the
// milestones block (components/MsBlock.jsx), Configure is the Edit button in the section's header (edit/UseCasesEdit.jsx, tools.ucEdit).
// Nothing visible changes: the same words, the same rows, the same Edit. A published file leaves the section out when it holds no milestone.
import { MsBlock } from "../components/MsBlock.jsx";
import { fromFile } from "../stores/report.js";
import { milestoneRows, todayIso } from "../logic/milestones.js";

export const READY = true;

export const isEmpty = (section, d) => !!fromFile.value && !milestoneRows(d && d.milestones, todayIso(), true).length;

export function View({ section, tools }) {
  return <MsBlock place={`sec-${section.id}`} tools={tools} section={section} />;
}

export function Configure({ section, tools }) {
  return tools && tools.ucEdit ? <tools.ucEdit.Configure section={section} /> : null;
}
