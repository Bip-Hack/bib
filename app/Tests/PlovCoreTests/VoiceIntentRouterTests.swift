import PlovCore
import Testing

@Suite("VoiceIntentRouter")
struct VoiceIntentRouterTests {
    @Test("Routes English and German Mac app control imperatives to desktopCommand")
    func routesDesktopImperatives() {
        let commands = [
            "Click Send",
            "Hey Bib, please open Downloads!",
            "Press Command S",
            "Scroll down",
            "Type hello world",
            "Switch to Safari",
            "Close tab",
            "Klicke auf Senden",
            "Öffne Downloads",
            "Hey Bib, kannst du bitte Downloads öffnen?",
            "Bitte drücke Command S",
            "Scrolle nach unten"
        ]
        for utterance in commands {
            let route = VoiceIntentRouter.route(transcript: utterance)
            #expect(route == .desktopCommand, "Expected desktopCommand for: \(utterance)")
        }
    }

    @Test("Distinguishes screen pointing queries from general geography questions")
    func distinguishesScreenLocationFromGeography() {
        let screenQueries = [
            "Where is the Send button?",
            "Where's my inbox?",
            "Point to Export",
            "Highlight Search",
            "Wo ist der Senden-Button?",
            "Zeige auf Einstellungen",
            "Find the settings menu"
        ]
        for query in screenQueries {
            #expect(VoiceIntentRouter.route(transcript: query) == .desktopCommand, "Expected desktopCommand for: \(query)")
        }

        let chatQueries = [
            "Where is Paris?",
            "Where is Germany?",
            "Wo ist Berlin?",
            "What is open source?",
            "Who won the 2014 World Cup?",
            "Wer hat die WM 2014 gewonnen?",
            "Tell me a quick joke",
            "Kannst du mir erklären was ein Schwarzes Loch ist?"
        ]
        for query in chatQueries {
            #expect(VoiceIntentRouter.route(transcript: query) == .streamingVoiceChat, "Expected streamingVoiceChat for: \(query)")
        }
    }

    @Test("Routes Teach Mode phrases and explicit toggle to teachCommand")
    func routesTeachMode() {
        #expect(VoiceIntentRouter.route(transcript: "How do I export a PDF?") == .teachCommand)
        #expect(VoiceIntentRouter.route(transcript: "Show me how to split screen") == .teachCommand)
        #expect(VoiceIntentRouter.route(transcript: "Wie kann ich das als PDF speichern?") == .teachCommand)

        let toggled = VoiceRoutingContext(isTeachModeEnabled: true)
        #expect(VoiceIntentRouter.route(transcript: "Export this", context: toggled) == .teachCommand)
    }

    @Test("Routes chDB memory questions and Compare Mode turns to desktopCommand")
    func routesMemoryAndCompare() {
        #expect(VoiceIntentRouter.route(transcript: "What did I do today?") == .desktopCommand)
        #expect(VoiceIntentRouter.route(transcript: "Was habe ich heute gemacht?") == .desktopCommand)

        let compareCtx = VoiceRoutingContext(isCompareModeEnabled: true)
        #expect(VoiceIntentRouter.route(transcript: "Summarize this window", context: compareCtx) == .desktopCommand)
    }

    @Test("Handles hands-free approval for safe actions while keeping destructive/2FA approvals visually gated")
    func handlesSafeVsHighRiskApprovals() {
        let safePending = VoiceRoutingContext(
            hasPendingApproval: true,
            pendingApprovalRequiresConfirmation: false
        )
        #expect(VoiceIntentRouter.route(transcript: "Do it", context: safePending) == .approvePending)
        #expect(VoiceIntentRouter.route(transcript: "Yes!", context: safePending) == .approvePending)
        #expect(VoiceIntentRouter.route(transcript: "Yes, do it", context: safePending) == .approvePending)
        #expect(VoiceIntentRouter.route(transcript: "Ja, mach es", context: safePending) == .approvePending)
        #expect(VoiceIntentRouter.route(transcript: "Mach es", context: safePending) == .approvePending)
        #expect(VoiceIntentRouter.route(transcript: "Hey Bib, go ahead", context: safePending) == .approvePending)
        #expect(VoiceIntentRouter.route(transcript: "Nah", context: safePending) == .declinePending)
        #expect(VoiceIntentRouter.route(transcript: "Cancel", context: safePending) == .declinePending)
        #expect(VoiceIntentRouter.route(transcript: "Nein", context: safePending) == .declinePending)
        #expect(VoiceIntentRouter.route(transcript: "Click Search instead", context: safePending) == .desktopCommand)

        let highRiskPending = VoiceRoutingContext(
            hasPendingApproval: true,
            pendingApprovalRequiresConfirmation: true
        )
        // High-risk / 2FA actions must NEVER auto-approve via voice, but voice CAN always cancel them.
        #expect(VoiceIntentRouter.route(transcript: "Do it", context: highRiskPending) != .approvePending)
        #expect(VoiceIntentRouter.route(transcript: "Yes", context: highRiskPending) != .approvePending)
        #expect(VoiceIntentRouter.route(transcript: "Cancel", context: highRiskPending) == .declinePending)
        #expect(VoiceIntentRouter.route(transcript: "Stop", context: highRiskPending) == .declinePending)
        #expect(VoiceIntentRouter.route(transcript: "Abbrechen", context: highRiskPending) == .declinePending)
    }

    @Test("Keeps lasso explanations on streaming voice chat while routing lasso imperatives to desktopCommand")
    func handlesLassoTurns() {
        let lassoCtx = VoiceRoutingContext(hasLassoSelection: true)
        #expect(VoiceIntentRouter.route(transcript: "What is this?", context: lassoCtx) == .streamingVoiceChat)
        #expect(VoiceIntentRouter.route(transcript: "Explain this button", context: lassoCtx) == .streamingVoiceChat)
        #expect(VoiceIntentRouter.route(transcript: "Click this", context: lassoCtx) == .desktopCommand)
        #expect(VoiceIntentRouter.route(transcript: "Klick das", context: lassoCtx) == .desktopCommand)
    }
}
