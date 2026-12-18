// What the last change did, with Undo while there is a step to undo (on the Dashboard in Edit only; every other page always has it). A toast may carry its own Undo, `local` (a function:
// a save that is not in the change log, such as About you), which the button calls instead of the change history's. The wrapper is always there then, so a
// screen reader hears each new message; an error stays until it is dismissed or the next change. The profile menu's note (what
// Preview or Export did) is shown in this same region, so the page has one live region (#147); on the Dashboard in View the profile
// menu draws the only one. Off the Dashboard with the page in View (#449: Add on Work items and a column width reset work there), it carries no
// data-edit-only mark: View has no edit control, and this only says what happened.
import { useEffect } from "preact/hooks";
import { mode, view } from "../stores/report.js";
import { toast } from "../stores/changes.js";
import { MenuNote } from "./ProfileMenu.jsx";
import { undoKey, dismissKey } from "./undoKey.js";
import { ToastCard } from "./ToastCard.jsx";
import { RefreshToast, refreshed } from "./RefreshToast.jsx";

export function Toast() {
  useEffect(() => {                                   // #197: Cmd or Ctrl+Z undoes the last change (undoKey.js)
    document.addEventListener("keydown", undoKey);
    window.addEventListener("keydown", dismissKey);   // on the window, after the page's own Esc handlers (they say so with preventDefault)
    return () => { document.removeEventListener("keydown", undoKey); window.removeEventListener("keydown", dismissKey); };
  }, []);
  if (mode.value !== "edit" && view.value === "dashboard") return refreshed.value ? <div class="toasts"><RefreshToast /></div> : null;      // View and Edit exist only on the Dashboard: the other pages always show it (ruled 02-11-2026); row 2385: the refresh toast sits in the fixed .toasts slot at the window foot, not in the page flow (no role on the wrapper: the toast carries its own live region)
  const t = toast.value, editing = mode.value === "edit";
  return (
    <div class="toasts" data-edit-only={editing ? "" : undefined} role={t && t.quiet ? undefined : "status"} aria-live={t && t.quiet ? "off" : "polite"}>      {/* a quiet toast (a section drop) is shown, not announced */}
      {t ? (
        <ToastCard t={t} />
      ) : null}
      <MenuNote />
      <RefreshToast />
    </div>
  );
}
