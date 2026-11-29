// Row 1626 AP19: the words of the connection splash and its failure card. Only ruled strings are written here (tests/test_readiness_splash_1626.py pins the list).
export const DID_NOT_CONNECT = (label) => `${label} did not connect`;                 // N10, ruled 29-11
export const CHECKING_NOW = "Checking now";                                            // N15, ruled: the working row's static text under reduced motion
export const secondsText = (ms) => `${(Math.round(ms / 100) / 10).toFixed(1)} seconds`;  // N13, ruled: one decimal, "2.1 seconds"
export const CHECK_AGAIN = "Check again";                                               // on main (AiSettings.jsx CHECK_AGAIN_LABEL), approved
export const TOO_SLOW = (label) => `${label} did not answer within 30 seconds. Press Check again.`;   // the shipped V_TOO_SLOW (ai_connect.py), approved
// Ruled 29-11, exactly as spec section 8 of 1626-ap19-spec-28-11.md writes them (N1 to N6, N8, N9, N11; N7 is dropped, ruled 29-11). N12 (the shortcut line)
// is left out on purpose and N14 (the strip) is dropped: no such string is drawn.
export const TITLE = "Checking that Claude is ready...";                                // N1
export const STEP_LABELS = { find: "Looking for Claude", safe: "Checking it is safe to use", signin: "Checking you are signed in…", ask: "Asking a test question" };   // N2 to N5 (N4 with its ellipsis, as ai_connect.py:46)
export const ONE_LINE = "This checks ask clark works. It sends one short test question.";   // N6
export const SKIP = "Skip";                                                             // N8
export const COPY_REPORT = "Copy the report";                                           // N9
export const CHANGED = (label, was, now) => `${label} was version ${was} and is now ${now}`;   // N11
