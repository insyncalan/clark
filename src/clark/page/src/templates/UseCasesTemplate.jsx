// Row 1189 PR-C: the Use cases section (store type usecases) as a library template. Its parts are the built-in's own: View draws the use
// case summary (components/UseCases.jsx), Configure is the Edit button in the section's header (edit/UseCasesEdit.jsx, tools.ucEdit).
// Nothing visible changes: the same words, the same rows, the same Edit. A published file leaves the section out when it holds no use case.
import { UseCases } from "../components/UseCases.jsx";
import { fromFile } from "../stores/report.js";

export const READY = true;

export const isEmpty = (section, data) => !!fromFile.value && !(data && data.use_cases && data.use_cases.length);

export function View({ section }) {
  return <UseCases section={section} />;
}

export function Configure({ section, tools }) {
  return tools && tools.ucEdit ? <tools.ucEdit.Configure section={section} /> : null;
}
