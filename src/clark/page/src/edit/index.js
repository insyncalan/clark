// The Edit parts, handed to the page as one object (`tools`). main.jsx passes this; view.jsx (the published page) passes nothing,
// so nothing under edit/ and neither stores/changes.js nor api.js is in a published file.
import "./fadeCopy.js";
import { Gutter } from "./Gutter.jsx";
import { Add } from "./Add.jsx";
import { Title } from "./Title.jsx";
import { Toggle } from "./Toggle.jsx";
import { Toast } from "./Toast.jsx";
import { SneakPeek as Words } from "./SneakPeek.jsx";
import { PeekTabs, PeekActivity, PeekHistory, PeekSource } from "./PeekActivity.jsx";
import { PeekFooter } from "./PeekFooter.jsx";
import { PeekLatest, PeekWarn, PeekUnsavedBar, latestDirty, isLatestDirty } from "./PeekLatest.jsx";
import { PeekItemTitle, PeekMilestoneTitle } from "./PeekHead.jsx";
import { chipPop, ClientLine } from "./PeekProps.jsx";
import { PeekChipLive } from "./PeekChipLive.jsx";
import { PeekWording } from "./PeekWording.jsx";
import { PeekPick } from "./PeekPick.jsx";
import { PeekMore } from "./PeekMore.jsx";
import { RecordMore } from "./RecordMore.jsx";
import { Cell } from "./cells/Cell.jsx";
import { Eye } from "./cells/Eye.jsx";
import { useColWidths } from "./colWidths.jsx";
import { useColumns } from "./ColumnsMenu.jsx";
import { Board } from "./Board.jsx";
import { ArchivedItems } from "./ArchivedItems.jsx";
import { BulkActions, BulkLayer, installBulk } from "./Bulk.jsx";
import { Publish } from "./Publish.jsx";
import { ReportBar } from "./ReportBar.jsx";
import { HeaderDate } from "./HeaderDate.jsx";
import { ProfileMenu, exportExcel } from "./ProfileMenu.jsx";
import { ProjectSwitch } from "./ProjectSwitch.jsx";
import { DemoBanner, NewProjectButton } from "./Demo.jsx";
import { Personal, Profile } from "./Personal.jsx";
import { Data } from "./Data.jsx";
import { Boxes } from "./Boxes.jsx";
import { ReviewDays } from "./ReviewDays.jsx";
import { GanttSetting } from "./GanttSetting.jsx";
import { AddPages } from "./AddPages.jsx";
import { GanttTabName } from "./GanttTabName.jsx";
import { GLANCE } from "./GlanceEdit.jsx";
import { ClientFolder } from "./ClientFolder.jsx";
import { Essentials } from "./Essentials.jsx";
import "../stores/motionPref.js";      // applies clark's own Motion choice at load
import { Movement } from "./Movement.jsx";
import { MilestonesPage } from "./MilestonesPage.jsx";
import { MsAdd } from "./MsAdd.jsx";
import { richOrPlain } from "../logic/richOrPlain.js";
import { MilestoneEdit, PeekMsLatest, msChipPop } from "./MilestonePeek.jsx";
import { RichField } from "./RichField.jsx";
import { richHint, richPrompts } from "./richHint.js";
import { startText } from "./startingText.js";
import { StartPrompt } from "./StartPrompt.jsx";
import { DocumentsEdit } from "./DocumentsEdit.jsx";
import { TrackerEdit } from "./TrackerEdit.jsx";
import { RichRead } from "./RichRead.jsx";
import { ItemRowsEdit } from "./ItemRowsEdit.jsx";
import { richOn } from "./richSave.js";
import { cleanHtml } from "../logic/cleanHtml.js";
import { Safety } from "./Safety.jsx";
import { Update } from "./Update.jsx";
import { Brands } from "./Brands.jsx";
import { ThemeSettings } from "./ThemeSettings.jsx";
import { Projects } from "./Projects.jsx";
import { RowMenu, peekDraft, copyLinkFor } from "./RowMenu.jsx";
import { UseCasesPage } from "./UseCasesPage.jsx";
import { UCEDIT } from "./UseCasesEdit.jsx";
import { Diagnostics } from "./Diagnostics.jsx";
import { FeedbackTag } from "./FeedbackTag.jsx";
import { Quit } from "./Quit.jsx";
import { PublishedPage } from "./PublishedPage.jsx";
import { installPageErrors } from "./pageErrors.js";
import { Palette } from "./Palette.jsx";
import { AskSettings } from "./AskSettings.jsx";
import { SlashEditor } from "./SlashEditor.jsx";
import { People } from "./People.jsx";
import { askOn, setAsk, loadAsk } from "./askState.js";
import { AskPanel } from "./AskPanel.jsx";
import { ReadinessSplash } from "./ReadinessSplash.jsx";
import { installModeKeys, installSettingsKey } from "./keys.js";
import { GanttTitle } from "./GanttTitle.jsx";
import { GanttBarNote } from "./GanttBarNote.jsx";
import { GANTT_EDIT_WORDS } from "./ganttWords.js";
import { createStoreHost } from "../gantt/logic/ganttStoreHost.js";
import { installAskKeys, openPanel, closePanel, panelOpen } from "./askPanelState.js";
import { HelpLayer } from "../help/Help.jsx";
import { SearchButton } from "./SearchButton.jsx";
import { AskAbout } from "./AskAbout.jsx";
import { AskButton } from "./AskButton.jsx";
import { Bell } from "./Bell.jsx";
import { CriticalBanner } from "./CriticalBanner.jsx";
import { pushNotices } from "./noticesState.js";
import { announceRefreshed } from "./RefreshToast.jsx";
import { AddDialog } from "./AddDialog.jsx";
import { addItem } from "./addItem.js";
import { MsEye, msNote, keepFocus as msKeepFocus } from "./MsEye.jsx";
import { MsAddBack } from "./MsAddBack.jsx";
import { MsLayers } from "./MsLayers.jsx";
import { ArchivedMilestones } from "./ArchivedMilestones.jsx";
import { HelpPeek } from "../help/HelpPeek.jsx";
import { addOverlay } from "../components/pick.js";
import { installKeys, openHelp, closeHelp, helpOpen, setCloseOthers, closeContext } from "../help/helpStore.js";
import { effect } from "@preact/signals";

// One right-hand panel at a time: the Help peek closes the ask panel as it opens, and the ask panel opening closes the Help peek.
setCloseOthers(() => closePanel());
addOverlay("#help-peek");                                   // Esc and clicks in the Help peek are the peek's, not the Work selection's
effect(() => { if (panelOpen.value) closeContext({ focus: false }); });
import { pictureUrl } from "../help/helpPictures.js";
import { templateEdit } from "./templates/index.js";
import { HAND_OVER } from "./HandOver.jsx";

// Help (#82) is among them: a published file has no Help panel and no "?" key.
// `clean` is the page's own cleaner for a saved body that View draws as text (Section.jsx); a body it refuses draws as nothing.
// Row 1078: a milestone's rich words (description, client wording) for the read-only peek; "" when the cleaner refuses them.
const richOf = (value) => { try { return richOrPlain(value || ""); } catch (e) { return ""; } };
const clean = (html) => { try { return cleanHtml(html || ""); } catch (e) { return ""; } };
// row 1195: a decision's Peek names the client switch as the Decisions sheet does; the published page has no such row, so the word lives in the Edit part only.
const clientRowName = (row) => (row.kind === "decision" ? "Visible to client" : "Shown to client");
export const EDIT = { ReadinessSplash, clean, msNote, clientRowName, richOf, DemoBanner, NewProjectButton, glance: GLANCE, Personal, Profile, Essentials, Data, Boxes, ReviewDays, GanttSetting, AddPages, GanttTabName, GanttTitle, GanttBarNote, ganttWords: GANTT_EDIT_WORDS, RichField, richHint, richPrompts, startText, StartPrompt, RichRead, DocumentsEdit, TrackerEdit, ItemRowsEdit, richOn, Gutter, ArchivedItems, ProjectSwitch, Add, Title, Toggle, Toast, Words, PeekTabs, PeekActivity, PeekHistory, PeekSource, PeekLatest, PeekWarn, PeekItemTitle, PeekMilestoneTitle, PeekMsLatest, PeekMsChipPop: msChipPop, PeekChipPop: chipPop, PeekChipLive, PeekClientLine: ClientLine, peekDraft, copyLinkFor, PeekUnsavedBar, PeekFooter, peekDirty: isLatestDirty, PeekWording, PeekPick, Cell, Eye, colWidths: useColWidths, columns: useColumns, Publish, ReportBar, HeaderDate, ProfileMenu, PublishedPage, exportExcel, ClientFolder, Safety, Update, Brands, ThemeSettings, Projects, Diagnostics, FeedbackTag, Quit, pageErrors: installPageErrors, AskSettings, People, ask: { on: () => askOn.value, set: setAsk, load: loadAsk }, MilestoneMore: Movement, MilestonesPage, MsAdd, MilestoneEdit, MsEye, msKeepFocus, MsAddBack, MsLayers, ArchivedMilestones, UseCasesPage, ucEdit: UCEDIT, Board, RowMenu, HelpLayer, SearchButton, AskButton, AskAbout, Bell, CriticalBanner, notices: { push: pushNotices, refreshed: announceRefreshed }, HelpPeek, AddDialog, addItem, Palette, templateEdit, AskPanel, modeKeys: { install: () => { installModeKeys(); installSettingsKey(); } }, askPanel: { open: openPanel, close: closePanel, isOpen: () => panelOpen.value, installKeys: installAskKeys }, help: { open: openHelp, close: closeHelp, isOpen: () => helpOpen.value, installKeys, pictureUrl }, Bulk: { Actions: BulkActions, Layer: BulkLayer, install: installBulk }, HandOver: HAND_OVER, ganttHost: createStoreHost, PeekMore, RecordMore, SlashEditor };
