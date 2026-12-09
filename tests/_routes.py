"""The server's routes as the tests expect them, in one place (#426).

A new route is added to src/clark/server.py and to the two lists below, and nowhere else in the tests: test_server.py and
test_publish_route.py both compare the server's route tables with these lists, and test_tpl_all_published.py reads the POST
list for the routes that change things. The lists stay written out (not read from the server) on purpose: a route that
appears or disappears without this file being changed fails the comparison, so an unplanned route never goes unseen.
"""
# Each route says which piece of work added it.
GET_ROUTES = (
    "/api/activity", "/api/providers", "/api/providers/progress", "/api/providers/ready", "/api/ai/status", "/api/as-at", "/api/ask/progress", "/api/ask-enabled", "/api/ask-instructions", "/api/ask-commands", "/api/ask-usage", "/api/ask-connectors", "/api/ask-files", "/api/ask-new-projects", "/api/theme", "/api/ask-folders", "/api/ask/status", "/api/backups", "/api/brands", "/api/data", "/api/demo", "/api/diagnostics",
    "/api/export", "/api/milestones", "/api/movement", "/api/notices", "/api/past-report", "/api/people", "/api/preferences", "/api/profile", "/api/projects", "/api/projects-overview",
    "/api/publication", "/api/publications", "/api/section-file", "/api/update", "/api/use-cases",
)     # #147: export; #136: movement; #180: profile; #47: asking; #42: activity; #443: the Published reports list and Open (neither writes anything); #349: as-at, rebuilt in a copy (writes nothing); #282: the update status; #944: the brand list; row 1221: section-file (read one listed file, Open and Download); row 1269: theme (the install's Theme); row 1295: ask-commands (the slash commands: read and change); row 1294: ask-new-projects (the starting value of asking for new projects and a project's own asking: read and change); row 1046: notices (the bell's file, read only)

POST_ROUTES = (
    "/api/providers/connect", "/api/providers/disconnect", "/api/providers/model", "/api/providers/size", "/api/providers/test", "/api/providers/verify", "/api/providers/place", "/api/providers/cancel", "/api/ai/live", "/api/ai/stop", "/api/ai/suggest", "/api/ask", "/api/ask-enabled", "/api/ask-instructions", "/api/ask-commands", "/api/ask-connectors", "/api/ask-files", "/api/ask-new-projects", "/api/projects-overview", "/api/theme", "/api/ask-folders", "/api/ask/change/apply", "/api/ask/change/dry", "/api/ask/open-source", "/api/ask/start", "/api/ask/stop",
    "/api/backups/copy-folder", "/api/backups/preview", "/api/backups/restore", "/api/brands/install", "/api/brands/remove", "/api/brands/review", "/api/brands/undo", "/api/change", "/api/client-folder", "/api/demo/clear", "/api/draft-email",
    "/api/draft-email/sent", "/api/excel-import", "/api/logging", "/api/logging/open-folder", "/api/open-mail", "/api/page-error", "/api/people", "/api/people/undo",
    "/api/preview", "/api/preferences", "/api/profile", "/api/project", "/api/notices", "/api/quit", "/api/publications/archive", "/api/publications/restore", "/api/publish", "/api/section-body", "/api/section-file", "/api/section-file-drop", "/api/section-image", "/api/sneak/read", "/api/undo",
    "/api/update/arm-undo", "/api/update/cancel", "/api/update/check", "/api/update/download", "/api/update/install", "/api/update/review", "/api/update/undo", "/api/word-export", "/api/word-import",
)     # #345 (Archive and Restore of one publication), #43, #111, #622 (the copy folder), #147, #180, #50, #47, #47e, #42, #96, #72 (the AI suggestion, its Stop and its status), #282 (the update routes; row 1327: check, download, cancel), and #48 (the two Word ones); #944 (the four brand routes); #836 (quit: stops the server, so a test never sends it a valid token in a loop over every route); item 444 (excel-import: the workbook, one step, no client folder; project: new and edit)


def unplanned(server):
    """What differs between the server's route tables and the lists above, as a dict (empty when they agree): the routes the
    server has that no list names ("extra") and the listed routes the server no longer has ("missing"), for GET and for POST."""
    out = {}
    for method, listed, table in (("GET", GET_ROUTES, server.GET_ROUTES), ("POST", POST_ROUTES, server.POST_ROUTES)):
        extra, missing = sorted(set(table) - set(listed)), sorted(set(listed) - set(table))
        if extra or missing:
            out[method] = {"extra": extra, "missing": missing}
    return out
