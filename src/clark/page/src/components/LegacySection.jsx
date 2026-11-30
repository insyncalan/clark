// Row 1189: the one place that draws a saved OLD At a glance (type glance) or Supporting documents (type docs) section. A new report
// has the glance template and the Files and links template instead (types glancetemplate and doclinks), so nothing new calls this:
// Section.jsx hands a section here only when isLegacy says its type is one of these two. The drawing is what Section.jsx drew before.
import { Glance } from "./Glance.jsx";
import { Documents } from "./Documents.jsx";

const LEGACY = new Set(["glance", "docs"]);

export function isLegacy(section) {
  return LEGACY.has(section.type);
}

export function LegacySection({ section, tools, clean }) {
  const editing = !!tools;
  return section.type === "glance" ? <Glance tools={tools} clean={clean} />
    : section.type === "docs" ? (editing ? <tools.DocumentsEdit section={section} /> : <Documents />)
    : null;
}
