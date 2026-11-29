import AppKit
import PlovCore

/// Menu bar `NSStatusItem` + global/local hotkey controller modeled cleanly after
/// Clicky's menu bar architecture (MIT).
@MainActor
final class MenuBarController: NSObject, NSMenuDelegate {
    private let state: PlovAppState
    private let onAskPlovik: @MainActor () -> Void
    private let onOptionSpaceDown: @MainActor () -> Void
    private let onOptionSpaceUp: @MainActor () -> Void
    private let onLassoHotkeyDown: @MainActor () -> Void
    private let onLassoHotkeyUp: @MainActor () -> Void
    private let onTalkMicTapped: @MainActor () -> Void
    private let onDictationKeyEdge: @MainActor (Bool) -> Void
    private let onDictationMenuToggle: @MainActor () -> Void
    private let onDictationCancel: @MainActor () -> Void
    private let onToggleVoiceOutput: @MainActor () -> Void
    private let onToggleSpicyMode: @MainActor () -> Void
    private let onToggleCompareMode: @MainActor () -> Void
    private let onPreviewCompare: @MainActor () -> Void
    private let onResetCompareScoreboard: @MainActor () -> Void
    private let onToggleBuddy: @MainActor () -> Void
    private let onSelectDockMode: @MainActor (NotchDockMode) -> Void
    private let onFloatBuddyOutsideNotch: @MainActor () -> Void
    private let onToggleSimulateNotch: @MainActor () -> Void
    private let onToggleNotchExpand: @MainActor () -> Void
    private let onSelectNotchEdge: @MainActor (NotchEdge) -> Void
    private let currentNotchEdge: @MainActor () -> NotchEdge
    private let onCycleDemoBeam: @MainActor () -> Void
    private let onPreviewTeachGuide: @MainActor () -> Void
    private let onPreviewLassoDemo: @MainActor () -> Void
    private let onPreviewGlassPanel: @MainActor () -> Void
    private let onAdvanceTeachStep: @MainActor () -> Void
    private let onClearBeam: @MainActor () -> Void
    private let onOpenFullHUD: @MainActor () -> Void
    private let onOpenWebHUD: @MainActor () -> Void
    private let onOpenSettings: @MainActor () -> Void
    private let onReloadBuddy: @MainActor () -> Void
    private let onResetBuddyPosition: @MainActor () -> Void
    private let onSelectBrainMode: @MainActor (BibBrainMode) -> Void
    private let settingsProvider: @MainActor () -> BibSettings

    private var statusItem: NSStatusItem?
    private let menu = NSMenu()
    private var statusSummaryItem: NSMenuItem?
    private var brainRootItem: NSMenuItem?
    private var brainModeItems: [BibBrainMode: NSMenuItem] = [:]
    private var talkToBibItem: NSMenuItem?
    private var dictationToggleItem: NSMenuItem?
    private var dictationSubmenuRootItem: NSMenuItem?
    private let dictationSubmenu = NSMenu()
    private var toggleVoiceItem: NSMenuItem?
    private var toggleSpicyItem: NSMenuItem?
    private var toggleCompareItem: NSMenuItem?
    private var resetCompareItem: NSMenuItem?
    private var toggleBuddyItem: NSMenuItem?
    private var toggleNotchExpandItem: NSMenuItem?
    private var dockInNotchItem: NSMenuItem?
    private var floatBuddyOutsideNotchItem: NSMenuItem?
    private var floatingWindowItem: NSMenuItem?
    private var simulateNotchItem: NSMenuItem?
    private var screenEdgeGlowItem: NSMenuItem?
    private var notchEdgeItems: [NotchEdge: NSMenuItem] = [:]
    private var demoBeamItem: NSMenuItem?
    private var nextTeachStepItem: NSMenuItem?
    private var clearBeamItem: NSMenuItem?

    private var globalKeyMonitor: Any?
    private var localKeyMonitor: Any?
    private var globalKeyUpMonitor: Any?
    private var localKeyUpMonitor: Any?
    private var globalFlagsMonitor: Any?
    private var localFlagsMonitor: Any?
    private var optionSpaceIsDown: Bool = false
    private var ctrlOptionLassoIsDown: Bool = false
    private var dictationHotkeyIsDown: Bool = false

    init(
        state: PlovAppState,
        onAskPlovik: @escaping @MainActor () -> Void,
        onOptionSpaceDown: @escaping @MainActor () -> Void,
        onOptionSpaceUp: @escaping @MainActor () -> Void,
        onLassoHotkeyDown: @escaping @MainActor () -> Void = {},
        onLassoHotkeyUp: @escaping @MainActor () -> Void = {},
        onTalkMicTapped: @escaping @MainActor () -> Void,
        onDictationKeyEdge: @escaping @MainActor (Bool) -> Void = { _ in },
        onDictationMenuToggle: @escaping @MainActor () -> Void = {},
        onDictationCancel: @escaping @MainActor () -> Void = {},
        onToggleVoiceOutput: @escaping @MainActor () -> Void,
        onToggleSpicyMode: @escaping @MainActor () -> Void = {},
        onToggleCompareMode: @escaping @MainActor () -> Void = {},
        onPreviewCompare: @escaping @MainActor () -> Void = {},
        onResetCompareScoreboard: @escaping @MainActor () -> Void = {},
        onToggleBuddy: @escaping @MainActor () -> Void,
        onSelectDockMode: @escaping @MainActor (NotchDockMode) -> Void,
        onFloatBuddyOutsideNotch: @escaping @MainActor () -> Void = {},
        onToggleSimulateNotch: @escaping @MainActor () -> Void,
        onToggleNotchExpand: @escaping @MainActor () -> Void,
        onSelectNotchEdge: @escaping @MainActor (NotchEdge) -> Void = { _ in },
        currentNotchEdge: @escaping @MainActor () -> NotchEdge = { .top },
        onCycleDemoBeam: @escaping @MainActor () -> Void,
        onPreviewTeachGuide: @escaping @MainActor () -> Void,
        onPreviewLassoDemo: @escaping @MainActor () -> Void = {},
        onPreviewGlassPanel: @escaping @MainActor () -> Void,
        onAdvanceTeachStep: @escaping @MainActor () -> Void,
        onClearBeam: @escaping @MainActor () -> Void,
        onOpenFullHUD: @escaping @MainActor () -> Void,
        onOpenWebHUD: @escaping @MainActor () -> Void = {},
        onOpenSettings: @escaping @MainActor () -> Void = {},
        onReloadBuddy: @escaping @MainActor () -> Void,
        onResetBuddyPosition: @escaping @MainActor () -> Void,
        onSelectBrainMode: @escaping @MainActor (BibBrainMode) -> Void = { _ in },
        settingsProvider: @escaping @MainActor () -> BibSettings = { BibSettings() }
    ) {
        self.state = state
        self.onAskPlovik = onAskPlovik
        self.onOptionSpaceDown = onOptionSpaceDown
        self.onOptionSpaceUp = onOptionSpaceUp
        self.onLassoHotkeyDown = onLassoHotkeyDown
        self.onLassoHotkeyUp = onLassoHotkeyUp
        self.onTalkMicTapped = onTalkMicTapped
        self.onDictationKeyEdge = onDictationKeyEdge
        self.onDictationMenuToggle = onDictationMenuToggle
        self.onDictationCancel = onDictationCancel
        self.onToggleVoiceOutput = onToggleVoiceOutput
        self.onToggleSpicyMode = onToggleSpicyMode
        self.onToggleCompareMode = onToggleCompareMode
        self.onPreviewCompare = onPreviewCompare
        self.onResetCompareScoreboard = onResetCompareScoreboard
        self.onToggleBuddy = onToggleBuddy
        self.onSelectDockMode = onSelectDockMode
        self.onFloatBuddyOutsideNotch = onFloatBuddyOutsideNotch
        self.onToggleSimulateNotch = onToggleSimulateNotch
        self.onToggleNotchExpand = onToggleNotchExpand
        self.onSelectNotchEdge = onSelectNotchEdge
        self.currentNotchEdge = currentNotchEdge
        self.onCycleDemoBeam = onCycleDemoBeam
        self.onPreviewTeachGuide = onPreviewTeachGuide
        self.onPreviewLassoDemo = onPreviewLassoDemo
        self.onPreviewGlassPanel = onPreviewGlassPanel
        self.onAdvanceTeachStep = onAdvanceTeachStep
        self.onClearBeam = onClearBeam
        self.onOpenFullHUD = onOpenFullHUD
        self.onOpenWebHUD = onOpenWebHUD
        self.onOpenSettings = onOpenSettings
        self.onReloadBuddy = onReloadBuddy
        self.onResetBuddyPosition = onResetBuddyPosition
        self.onSelectBrainMode = onSelectBrainMode
        self.settingsProvider = settingsProvider
        super.init()
    }

    func start() {
        createStatusItem()
        installHotkeyMonitors()
        installRegisteredHotkeys()
    }

    /// Push-to-talk and the command HUD as registered system hotkeys: they work without
    /// Accessibility permission (the NSEvent monitors above need it) and report press + release.
    private func installRegisteredHotkeys() {
        let settings = settingsProvider()
        let center = CarbonHotKeyCenter.shared
        center.unregisterAll()
        center.register(
            keyCode: settings.pushToTalkHotkey.keyCode,
            modifiers: settings.pushToTalkHotkey.modifiers,
            onDown: { [weak self] in
                guard let self, !self.optionSpaceIsDown else { return }
                self.optionSpaceIsDown = true
                self.onOptionSpaceDown()
            },
            onUp: { [weak self] in
                guard let self, self.optionSpaceIsDown else { return }
                self.optionSpaceIsDown = false
                self.onOptionSpaceUp()
            }
        )
        center.register(
            keyCode: settings.commandHUDHotkey.keyCode,
            modifiers: settings.commandHUDHotkey.modifiers,
            onDown: { [weak self] in self?.onAskPlovik() }
        )
    }

    func stop() {
        CarbonHotKeyCenter.shared.unregisterAll()
        for monitor in [
            globalKeyMonitor,
            localKeyMonitor,
            globalKeyUpMonitor,
            localKeyUpMonitor,
            globalFlagsMonitor,
            localFlagsMonitor,
        ] {
            if let monitor {
                NSEvent.removeMonitor(monitor)
            }
        }
        globalKeyMonitor = nil
        localKeyMonitor = nil
        globalKeyUpMonitor = nil
        localKeyUpMonitor = nil
        globalFlagsMonitor = nil
        localFlagsMonitor = nil
        optionSpaceIsDown = false
        ctrlOptionLassoIsDown = false
        dictationHotkeyIsDown = false
        if let statusItem {
            NSStatusBar.system.removeStatusItem(statusItem)
            self.statusItem = nil
        }
    }

    // MARK: - Menu Bar Setup

    private func createStatusItem() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let button = item.button {
            button.image = makePlovStatusIcon()
            button.image?.isTemplate = true
            button.toolTip = "BIP Local AI Buddy"
        }

        menu.delegate = self
        buildMenuItems()
        item.menu = menu
        statusItem = item
    }

    private func buildMenuItems() {
        menu.removeAllItems()

        let summary = NSMenuItem(title: "BIP · Starting...", action: nil, keyEquivalent: "")
        summary.isEnabled = false
        menu.addItem(summary)
        statusSummaryItem = summary

        menu.addItem(.separator())

        let askPlovik = NSMenuItem(
            title: "Ask BIP... (Tap ⌥Space / ⌥⌘P)",
            action: #selector(handleAskPlovik),
            keyEquivalent: "p"
        )
        askPlovik.keyEquivalentModifierMask = [.option, .command]
        askPlovik.target = self
        menu.addItem(askPlovik)

        let talkToBib = NSMenuItem(
            title: "Talk to BIP (Hold ⌥Space)",
            action: #selector(handleTalkMicTapped),
            keyEquivalent: ""
        )
        talkToBib.target = self
        menu.addItem(talkToBib)
        talkToBibItem = talkToBib

        let dictationToggle = NSMenuItem(
            title: "Dictate (Hold Right ⌥)",
            action: #selector(handleDictationMenuToggle),
            keyEquivalent: ""
        )
        dictationToggle.target = self
        menu.addItem(dictationToggle)
        dictationToggleItem = dictationToggle

        let dictationRoot = NSMenuItem(
            title: "Dictation (Whisper Turbo)",
            action: nil,
            keyEquivalent: ""
        )
        dictationRoot.submenu = dictationSubmenu
        menu.addItem(dictationRoot)
        dictationSubmenuRootItem = dictationRoot

        let brainMenu = NSMenu()
        for mode in BibBrainMode.allCases {
            let item = NSMenuItem(
                title: mode.menuTitle,
                action: #selector(handleSelectBrainMode(_:)),
                keyEquivalent: ""
            )
            item.target = self
            item.representedObject = mode.rawValue
            brainMenu.addItem(item)
            brainModeItems[mode] = item
        }
        let brainRoot = NSMenuItem(title: "Brain: Offline", action: nil, keyEquivalent: "")
        brainRoot.submenu = brainMenu
        menu.addItem(brainRoot)
        brainRootItem = brainRoot

        let toggleVoice = NSMenuItem(
            title: "Voice Output: ON (Phonon)",
            action: #selector(handleToggleVoiceOutput),
            keyEquivalent: "v"
        )
        toggleVoice.keyEquivalentModifierMask = [.option, .command]
        toggleVoice.target = self
        menu.addItem(toggleVoice)
        toggleVoiceItem = toggleVoice

        let toggleSpicy = NSMenuItem(
            title: "BIP Tone: Spicy (1-Click Clean)",
            action: #selector(handleToggleSpicyMode),
            keyEquivalent: "s"
        )
        toggleSpicy.keyEquivalentModifierMask = [.option, .command]
        toggleSpicy.target = self
        menu.addItem(toggleSpicy)
        toggleSpicyItem = toggleSpicy

        let toggleCompare = NSMenuItem(
            title: "Compare Mode: Base vs BIP (⌥⌘C)",
            action: #selector(handleToggleCompareMode),
            keyEquivalent: "c"
        )
        toggleCompare.keyEquivalentModifierMask = [.option, .command]
        toggleCompare.target = self
        menu.addItem(toggleCompare)
        toggleCompareItem = toggleCompare

        let previewCompare = NSMenuItem(
            title: "Preview Base vs BIP Overlay",
            action: #selector(handlePreviewCompare),
            keyEquivalent: ""
        )
        previewCompare.target = self
        menu.addItem(previewCompare)

        let resetCompare = NSMenuItem(
            title: "Reset Compare Scoreboard",
            action: #selector(handleResetCompareScoreboard),
            keyEquivalent: ""
        )
        resetCompare.target = self
        menu.addItem(resetCompare)
        resetCompareItem = resetCompare

        let toggleBuddy = NSMenuItem(
            title: "Hide Buddy",
            action: #selector(handleToggleBuddy),
            keyEquivalent: "b"
        )
        toggleBuddy.keyEquivalentModifierMask = [.option, .command]
        toggleBuddy.target = self
        menu.addItem(toggleBuddy)
        toggleBuddyItem = toggleBuddy

        let toggleNotchExpand = NSMenuItem(
            title: "Open BIP's Notch",
            action: #selector(handleToggleNotchExpand),
            keyEquivalent: "n"
        )
        toggleNotchExpand.keyEquivalentModifierMask = [.option, .command]
        toggleNotchExpand.target = self
        menu.addItem(toggleNotchExpand)
        toggleNotchExpandItem = toggleNotchExpand

        menu.addItem(.separator())

        let dockInNotch = NSMenuItem(
            title: "Dock in Notch",
            action: #selector(handleSelectNotchDock),
            keyEquivalent: ""
        )
        dockInNotch.target = self
        menu.addItem(dockInNotch)
        dockInNotchItem = dockInNotch

        let floatOutside = NSMenuItem(
            title: "Float Buddy Outside Notch",
            action: #selector(handleFloatBuddyOutsideNotch),
            keyEquivalent: ""
        )
        floatOutside.target = self
        menu.addItem(floatOutside)
        floatBuddyOutsideNotchItem = floatOutside

        let edgeMenu = NSMenu()
        for edge in NotchEdge.allCases {
            let item = NSMenuItem(
                title: edge.title,
                action: #selector(handleSelectNotchEdge(_:)),
                keyEquivalent: ""
            )
            item.target = self
            item.representedObject = edge.rawValue
            edgeMenu.addItem(item)
            notchEdgeItems[edge] = item
        }
        let edgeParent = NSMenuItem(title: "Notch Edge", action: nil, keyEquivalent: "")
        edgeParent.submenu = edgeMenu
        menu.addItem(edgeParent)

        let floatingWindow = NSMenuItem(
            title: "Floating Window",
            action: #selector(handleSelectFloatingWindow),
            keyEquivalent: ""
        )
        floatingWindow.target = self
        menu.addItem(floatingWindow)
        floatingWindowItem = floatingWindow

        let simulateNotch = NSMenuItem(
            title: "Simulate Notch (Preview)",
            action: #selector(handleToggleSimulateNotch),
            keyEquivalent: ""
        )
        simulateNotch.target = self
        menu.addItem(simulateNotch)
        simulateNotchItem = simulateNotch

        let edgeGlow = NSMenuItem(
            title: "Screen-Edge Glow",
            action: #selector(handleToggleScreenEdgeGlow),
            keyEquivalent: ""
        )
        edgeGlow.target = self
        menu.addItem(edgeGlow)
        screenEdgeGlowItem = edgeGlow

        menu.addItem(.separator())

        let demoBeam = NSMenuItem(
            title: "Cycle Demo BorderBeam Preview",
            action: #selector(handleCycleDemoBeam),
            keyEquivalent: "d"
        )
        demoBeam.keyEquivalentModifierMask = [.option, .command]
        demoBeam.target = self
        menu.addItem(demoBeam)
        demoBeamItem = demoBeam

        let previewTeach = NSMenuItem(
            title: "Preview Teach Mode Guide (⌥⌘T)",
            action: #selector(handlePreviewTeachGuide),
            keyEquivalent: "t"
        )
        previewTeach.keyEquivalentModifierMask = [.option, .command]
        previewTeach.target = self
        menu.addItem(previewTeach)

        let previewLasso = NSMenuItem(
            title: "Preview Spatial Lasso (Hold ⌃⌥ / ⌥⌘L)",
            action: #selector(handlePreviewLassoDemo),
            keyEquivalent: "l"
        )
        previewLasso.keyEquivalentModifierMask = [.option, .command]
        previewLasso.target = self
        menu.addItem(previewLasso)

        let previewPanel = NSMenuItem(
            title: "Preview Glass Panel (⌥⌘G)",
            action: #selector(handlePreviewGlassPanel),
            keyEquivalent: "g"
        )
        previewPanel.keyEquivalentModifierMask = [.option, .command]
        previewPanel.target = self
        menu.addItem(previewPanel)

        let nextTeachStep = NSMenuItem(
            title: "Next Teach Step",
            action: #selector(handleAdvanceTeachStep),
            keyEquivalent: ""
        )
        nextTeachStep.target = self
        menu.addItem(nextTeachStep)
        nextTeachStepItem = nextTeachStep

        let clearBeam = NSMenuItem(
            title: "Clear Drawings & Beam (Esc)",
            action: #selector(handleClearBeam),
            keyEquivalent: ""
        )
        clearBeam.target = self
        menu.addItem(clearBeam)
        clearBeamItem = clearBeam

        menu.addItem(.separator())

        let openSettings = NSMenuItem(
            title: "Settings…",
            action: #selector(handleOpenSettings),
            keyEquivalent: ","
        )
        openSettings.keyEquivalentModifierMask = [.command]
        openSettings.target = self
        menu.addItem(openSettings)

        let openHUD = NSMenuItem(
            title: "Open Control Room",
            action: #selector(handleOpenFullHUD),
            keyEquivalent: "h"
        )
        openHUD.keyEquivalentModifierMask = [.option, .command]
        openHUD.target = self
        menu.addItem(openHUD)

        // Developer fallback, hidden: appears in place of the item above while Shift is held.
        let openWebHUD = NSMenuItem(
            title: "Open Web HUD in Browser (Developer)",
            action: #selector(handleOpenWebHUD),
            keyEquivalent: "h"
        )
        openWebHUD.keyEquivalentModifierMask = [.option, .command, .shift]
        openWebHUD.isAlternate = true
        openWebHUD.target = self
        menu.addItem(openWebHUD)

        let reloadBuddy = NSMenuItem(
            title: "Reload Buddy Overlay",
            action: #selector(handleReloadBuddy),
            keyEquivalent: "r"
        )
        reloadBuddy.keyEquivalentModifierMask = [.option, .command]
        reloadBuddy.target = self
        menu.addItem(reloadBuddy)

        let resetPosition = NSMenuItem(
            title: "Reset Buddy Position",
            action: #selector(handleResetPosition),
            keyEquivalent: ""
        )
        resetPosition.target = self
        menu.addItem(resetPosition)

        menu.addItem(.separator())

        let quitItem = NSMenuItem(
            title: "Quit BIP",
            action: #selector(handleQuit),
            keyEquivalent: "q"
        )
        quitItem.target = self
        menu.addItem(quitItem)
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        let latencyPart = state.latencyMs.map { " · \($0) ms" } ?? ""
        let voicePart = state.isVoiceEnabled ? "Voice ON" : "Voice OFF"
        let tonePart = state.isSpicyMode ? "Spicy" : "Clean"
        let cloudPart: String = switch state.cloudHandoffStatus {
        case .cloudOnline, .resumedOnline: " · Cloud Online"
        case .offlineFallback: " · Offline Fallback"
        default: ""
        }
        statusSummaryItem?.title = "\(state.connectionState.rawValue) · \(state.activeModelTier)\(cloudPart) · \(tonePart) · \(voicePart)\(latencyPart)"

        talkToBibItem?.title = state.isVoiceListening
            ? "Stop Listening & Send to BIP"
            : "Talk to BIP (Hold ⌥Space)"
        talkToBibItem?.state = state.isVoiceListening ? .on : .off

        let dSettings = state.dictationSettings
        let modeVerb = dSettings.activationMode == .toggle ? "Press" : "Hold"
        dictationToggleItem?.title = state.isDictationRecording
            ? "Stop Dictation & Insert Text"
            : "Dictate (\(modeVerb) \(dSettings.hotkey.shortBadge) · \(dSettings.language.shortBadge))"
        dictationToggleItem?.state = state.isDictationRecording ? .on : .off
        rebuildDictationSubmenu()

        let activeBrain = settingsProvider().effectiveBrainMode
        brainRootItem?.title = "Brain: \(activeBrain.title)"
        for (mode, item) in brainModeItems {
            item.state = (mode == activeBrain) ? .on : .off
        }

        if state.isVoiceEnabled {
            let speakingSuffix = state.isVoiceSpeaking ? " · Speaking..." : ""
            toggleVoiceItem?.title = "Voice Output: ON (\(state.voiceProviderShortLabel))\(speakingSuffix)"
            toggleVoiceItem?.state = .on
        } else {
            toggleVoiceItem?.title = "Voice Output: OFF (Muted)"
            toggleVoiceItem?.state = .off
        }

        if state.isSpicyMode {
            toggleSpicyItem?.title = "BIP Tone: Spicy (Click for Jury-Safe Clean)"
            toggleSpicyItem?.state = .on
        } else {
            toggleSpicyItem?.title = "BIP Tone: Clean (Jury-Safe)"
            toggleSpicyItem?.state = .off
        }

        let sb = state.compareScoreboard
        let scoreSuffix = sb.rounds > 0 ? " · Base \(sb.baseCorrect)/\(sb.rounds) vs BIP \(sb.bibCorrect)/\(sb.rounds)" : ""
        toggleCompareItem?.title = state.isCompareModeEnabled
            ? "Compare Mode: Base vs BIP ON\(scoreSuffix)"
            : "Compare Mode: Base vs BIP (⌥⌘C)"
        toggleCompareItem?.state = state.isCompareModeEnabled ? .on : .off
        resetCompareItem?.isHidden = sb.rounds == 0

        let buddyKindLabel = state.dockMode == .notch ? "BIP's Notch" : "Floating BIP"
        toggleBuddyItem?.title = state.isBuddyVisible ? "Hide \(buddyKindLabel)" : "Show \(buddyKindLabel)"

        toggleNotchExpandItem?.isHidden = state.dockMode != .notch || !state.isBuddyVisible
        toggleNotchExpandItem?.title = state.notchState == .expanded
            ? "Fold BIP's Notch"
            : "Open BIP's Notch"

        dockInNotchItem?.title = state.hasHardwareNotch ? "Dock in Notch" : "Dock in Top Notch"
        dockInNotchItem?.state = (state.dockMode == .notch && !state.isNotchFloating) ? .on : .off
        floatBuddyOutsideNotchItem?.state = (state.dockMode == .notch && state.isNotchFloating) ? .on : .off
        floatingWindowItem?.state = state.dockMode == .floating ? .on : .off
        let activeEdge = currentNotchEdge()
        for (edge, item) in notchEdgeItems {
            item.state = (state.dockMode == .notch && !state.isNotchFloating && edge == activeEdge) ? .on : .off
        }

        simulateNotchItem?.state = state.simulateNotch ? .on : .off
        simulateNotchItem?.isHidden = state.hasHardwareNotch
        screenEdgeGlowItem?.state = state.isScreenEdgeGlowEnabled ? .on : .off

        demoBeamItem?.title = state.isDemoPreviewActive
            ? "Next Demo Beam State (\(state.beamMode.label))"
            : "Preview BorderBeam Overlay"

        if let teach = state.teachSession, !teach.isCompleted, let current = teach.currentStep {
            nextTeachStepItem?.isHidden = false
            nextTeachStepItem?.title = "Complete Step \(current.step)/\(teach.totalCount): \(current.title)"
        } else {
            nextTeachStepItem?.isHidden = true
        }

        clearBeamItem?.title = state.hasActiveAnnotations
            ? "Clear Overlay Drawings (Esc)"
            : "Clear Beam Overlay"
    }

    /// BIP's identity at menu bar size: the cat-loaf head from the app icon with its two
    /// flat-lidded eyes cut out, drawn from the same geometry as `assets/brand/build_brand.py`
    /// (1000-unit design grid) so it stays crisp at every scale as a template image.
    private func makePlovStatusIcon() -> NSImage {
        let size = NSSize(width: 20, height: 18)
        let image = NSImage(size: size, flipped: true) { _ in
            // Head spans x 132...868, y 186...806 on the design grid; fit it to 15.5 pt tall.
            let scale: CGFloat = 15.5 / 620
            let originX = (size.width - 736 * scale) / 2 - 132 * scale
            let originY = (size.height - 620 * scale) / 2 - 186 * scale
            func point(_ x: CGFloat, _ y: CGFloat) -> NSPoint {
                NSPoint(x: originX + x * scale, y: originY + y * scale)
            }
            let head = NSBezierPath()
            head.move(to: point(500, 300))
            head.line(to: point(612, 300))
            head.curve(to: point(650, 281), controlPoint1: point(628, 300), controlPoint2: point(640, 293))
            head.line(to: point(712, 207))
            head.curve(to: point(769, 219), controlPoint1: point(730, 186), controlPoint2: point(762, 192))
            head.line(to: point(790, 300))
            head.curve(to: point(868, 528), controlPoint1: point(838, 360), controlPoint2: point(868, 440))
            head.curve(to: point(500, 806), controlPoint1: point(868, 700), controlPoint2: point(712, 806))
            head.curve(to: point(132, 528), controlPoint1: point(288, 806), controlPoint2: point(132, 700))
            head.curve(to: point(210, 300), controlPoint1: point(132, 440), controlPoint2: point(162, 360))
            head.line(to: point(231, 219))
            head.curve(to: point(288, 207), controlPoint1: point(238, 192), controlPoint2: point(270, 186))
            head.line(to: point(350, 281))
            head.curve(to: point(388, 300), controlPoint1: point(360, 293), controlPoint2: point(372, 300))
            head.close()
            // Eyes are larger than in the icon so the cut-outs survive at 16 px.
            let eyeWidth: CGFloat = 176
            let eyeHeight: CGFloat = 112
            let eyeTop: CGFloat = 468
            for eyeCenterX in [CGFloat(382), CGFloat(618)] {
                let left = eyeCenterX - eyeWidth / 2
                let right = eyeCenterX + eyeWidth / 2
                head.move(to: point(left, eyeTop))
                head.line(to: point(right, eyeTop))
                head.curve(
                    to: point(eyeCenterX, eyeTop + eyeHeight),
                    controlPoint1: point(right, eyeTop + eyeHeight * 0.72),
                    controlPoint2: point(eyeCenterX + eyeWidth * 0.28, eyeTop + eyeHeight)
                )
                head.curve(
                    to: point(left, eyeTop),
                    controlPoint1: point(eyeCenterX - eyeWidth * 0.28, eyeTop + eyeHeight),
                    controlPoint2: point(left, eyeTop + eyeHeight * 0.72)
                )
                head.close()
            }
            head.windingRule = .evenOdd
            NSColor.black.setFill()
            head.fill()
            return true
        }
        image.isTemplate = true
        return image
    }

    // MARK: - Global & Local Shortcuts (⌥Space, ⌥⌘P, ⌥⌘B, ⌥⌘D, ⌥⌘H, ⌥⌘R)

    private func installHotkeyMonitors() {
        globalKeyMonitor = NSEvent.addGlobalMonitorForEvents(matching: .keyDown) { [weak self] event in
            let chars = event.charactersIgnoringModifiers?.lowercased() ?? ""
            let keyCode = event.keyCode
            let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask).rawValue
            let isRepeat = event.isARepeat
            Task { @MainActor [weak self] in
                self?.dispatchShortcut(
                    characters: chars,
                    keyCode: keyCode,
                    modifierRawValue: flags,
                    isRepeat: isRepeat
                )
            }
        }

        localKeyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            let chars = event.charactersIgnoringModifiers?.lowercased() ?? ""
            let keyCode = event.keyCode
            let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask).rawValue
            let isRepeat = event.isARepeat
            let handled = MainActor.assumeIsolated {
                self?.dispatchShortcut(
                    characters: chars,
                    keyCode: keyCode,
                    modifierRawValue: flags,
                    isRepeat: isRepeat
                ) ?? false
            }
            return handled ? nil : event
        }

        globalKeyUpMonitor = NSEvent.addGlobalMonitorForEvents(matching: .keyUp) { [weak self] event in
            let keyCode = event.keyCode
            Task { @MainActor [weak self] in
                self?.handleKeyUp(keyCode: keyCode)
            }
        }

        localKeyUpMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyUp) { [weak self] event in
            let keyCode = event.keyCode
            let handled = MainActor.assumeIsolated {
                self?.handleKeyUp(keyCode: keyCode) ?? false
            }
            return handled ? nil : event
        }

        globalFlagsMonitor = NSEvent.addGlobalMonitorForEvents(matching: .flagsChanged) { [weak self] event in
            let rawFlags = event.modifierFlags.rawValue
            let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask).rawValue
            let keyCode = event.keyCode
            Task { @MainActor [weak self] in
                self?.handleFlagsChanged(
                    modifierRawValue: flags,
                    deviceRawFlags: rawFlags,
                    keyCode: keyCode
                )
            }
        }

        localFlagsMonitor = NSEvent.addLocalMonitorForEvents(matching: .flagsChanged) { [weak self] event in
            let rawFlags = event.modifierFlags.rawValue
            let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask).rawValue
            let keyCode = event.keyCode
            MainActor.assumeIsolated {
                self?.handleFlagsChanged(
                    modifierRawValue: flags,
                    deviceRawFlags: rawFlags,
                    keyCode: keyCode
                )
            }
            return event
        }
    }

    @discardableResult
    private func handleKeyUp(keyCode: UInt16) -> Bool {
        let activeSettings = settingsProvider()
        if keyCode == activeSettings.pushToTalkHotkey.keyCode, optionSpaceIsDown {
            optionSpaceIsDown = false
            onOptionSpaceUp()
            return true
        }
        let presetHotkey = state.dictationSettings.hotkey
        let matchesPreset = !presetHotkey.isModifierOnly && keyCode == presetHotkey.keyCode
        let matchesSettingsCombo = keyCode == activeSettings.dictationHotkey.keyCode
        if dictationHotkeyIsDown && (matchesPreset || matchesSettingsCombo) {
            dictationHotkeyIsDown = false
            onDictationKeyEdge(false)
            return true
        }
        return false
    }

    private func handleFlagsChanged(
        modifierRawValue: UInt,
        deviceRawFlags: UInt,
        keyCode: UInt16
    ) {
        let flags = NSEvent.ModifierFlags(rawValue: modifierRawValue)
        let primary = flags.intersection([.command, .option, .control, .shift])

        let pttMods = settingsProvider().pushToTalkHotkey.modifiers
        let currentMods = BibShortcutRecorderView.extractModifiers(from: primary)
        if optionSpaceIsDown && !currentMods.isSuperset(of: pttMods) {
            optionSpaceIsDown = false
            onOptionSpaceUp()
        }

        // Release keyed dictation shortcut if its modifier was released before the key itself.
        let dictationHotkey = state.dictationSettings.hotkey
        if dictationHotkeyIsDown && !dictationHotkey.isModifierOnly {
            let modifierHeld: Bool = switch dictationHotkey {
            case .optionD: flags.contains(.option)
            case .controlShiftSpace: flags.contains(.control) && flags.contains(.shift)
            default: false
            }
            if !modifierHeld {
                dictationHotkeyIsDown = false
                onDictationKeyEdge(false)
            }
        }

        // Modifier-only dictation hotkeys (Right ⌥, Fn/Globe, Right ⌘).
        // Checking exact keyCode + device-dependent modifier bits ensures Left Option never
        // triggers Right Option, and Control+Option lasso never collides with Dictation.
        if state.dictationSettings.isEnabled && dictationHotkey.isModifierOnly {
            let isMatchDown: Bool = switch dictationHotkey {
            case .rightOption:
                // NX_DEVICERALTKEYMASK = 0x00000040
                keyCode == 61 && primary == [.option] && ((deviceRawFlags & 0x0000_0040) != 0)
            case .fnGlobe:
                keyCode == 63 && primary.isEmpty && flags.contains(.function)
            case .rightCommand:
                // NX_DEVICERCMDKEYMASK = 0x00000010
                keyCode == 54 && primary == [.command] && ((deviceRawFlags & 0x0000_0010) != 0)
            default:
                false
            }

            let isStillDown: Bool = switch dictationHotkey {
            case .rightOption:
                flags.contains(.option) && ((deviceRawFlags & 0x0000_0040) != 0) && primary == [.option]
            case .fnGlobe:
                flags.contains(.function) && primary.isEmpty
            case .rightCommand:
                flags.contains(.command) && ((deviceRawFlags & 0x0000_0010) != 0) && primary == [.command]
            default:
                false
            }

            if isMatchDown && !dictationHotkeyIsDown && !optionSpaceIsDown && !ctrlOptionLassoIsDown {
                dictationHotkeyIsDown = true
                onDictationKeyEdge(true)
            } else if dictationHotkeyIsDown && !isStillDown {
                dictationHotkeyIsDown = false
                onDictationKeyEdge(false)
            }
        }

        // HeyClicky-style Spatial Lasso + Push-to-Talk chord: hold Control+Option (⌃⌥)
        // and glide cursor around any UI element while speaking.
        let isExactCtrlOption = primary == [.control, .option]
        if isExactCtrlOption && !ctrlOptionLassoIsDown && !optionSpaceIsDown && !dictationHotkeyIsDown {
            ctrlOptionLassoIsDown = true
            onLassoHotkeyDown()
        } else if ctrlOptionLassoIsDown && !isExactCtrlOption {
            ctrlOptionLassoIsDown = false
            onLassoHotkeyUp()
        }
    }

    @discardableResult
    private func dispatchShortcut(
        characters: String,
        keyCode: UInt16,
        modifierRawValue: UInt,
        isRepeat: Bool
    ) -> Bool {
        let primaryFlags = NSEvent.ModifierFlags(rawValue: modifierRawValue)
            .intersection([.command, .option, .control, .shift])
        let currentMods = BibShortcutRecorderView.extractModifiers(from: primaryFlags)
        let activeSettings = settingsProvider()

        // Cmd+, opens Bib Settings from anywhere when Bib is focused.
        if !isRepeat && primaryFlags == [.command] && characters == "," {
            onOpenSettings()
            return true
        }

        // Configurable Cancel / Clear Overlay hotkey (default Escape): cancels active dictation first,
        // or clears screen overlays.
        if activeSettings.cancelHotkey.matches(keyCode: keyCode, modifiers: currentMods) {
            if state.isDictationRecording || state.dictationPhase.isBusy {
                dictationHotkeyIsDown = false
                onDictationCancel()
                return true
            }
            if (state.hasActiveAnnotations || state.lassoSession.isVisible || state.activeComparison != nil)
                && !state.isGlassPanelOpen && state.pendingApproval == nil && state.commandAnswer == nil {
                onClearBeam()
                return true
            }
        }

        // Keyed dictation shortcuts: supports both the dictation preset (Option+D, Ctrl+Shift+Space)
        // and the custom Dictation shortcut recorded in Settings > General > Shortcuts.
        let dictationHotkey = state.dictationSettings.hotkey
        if state.dictationSettings.isEnabled {
            let matchesPresetKeyed: Bool = switch dictationHotkey {
            case .optionD:
                primaryFlags == [.option] && (keyCode == 2 || characters == "d")
            case .controlShiftSpace:
                primaryFlags == [.control, .shift] && (keyCode == 49 || characters == " ")
            default:
                false
            }
            let matchesSettingsRecorder = activeSettings.dictationHotkey.matches(
                keyCode: keyCode,
                modifiers: currentMods
            )
            if matchesPresetKeyed || matchesSettingsRecorder {
                if isRepeat { return true }
                if !dictationHotkeyIsDown {
                    dictationHotkeyIsDown = true
                    onDictationKeyEdge(true)
                }
                return true
            }
        }

        // Configurable Push-to-Talk hotkey (default Option+Space).
        if activeSettings.pushToTalkHotkey.matches(keyCode: keyCode, modifiers: currentMods) {
            if isRepeat {
                return true
            }
            if dictationHotkeyIsDown {
                // User pressed Right Option + Space intending Bib voice agent; cancel dictation.
                dictationHotkeyIsDown = false
                onDictationCancel()
            }
            if !optionSpaceIsDown {
                optionSpaceIsDown = true
                onOptionSpaceDown()
            }
            return true
        }

        // Configurable Command HUD hotkey (default Option+Cmd+P).
        if !isRepeat && activeSettings.commandHUDHotkey.matches(keyCode: keyCode, modifiers: currentMods) {
            onAskPlovik()
            return true
        }

        // Configurable Dictation hotkey hook (default Ctrl+Option+Space).
        if !isRepeat && activeSettings.dictationHotkey.matches(keyCode: keyCode, modifiers: currentMods) {
            NotificationCenter.default.post(name: .bibDictationHotkeyTriggered, object: nil)
            return true
        }

        guard !isRepeat, primaryFlags == [.option, .command] else { return false }

        switch characters {
        case "p":
            onAskPlovik()
            return true
        case "v":
            onToggleVoiceOutput()
            return true
        case "s":
            onToggleSpicyMode()
            return true
        case "c":
            onToggleCompareMode()
            return true
        case "b":
            onToggleBuddy()
            return true
        case "n":
            onToggleNotchExpand()
            return true
        case "d":
            onCycleDemoBeam()
            return true
        case "t":
            onPreviewTeachGuide()
            return true
        case "l":
            onPreviewLassoDemo()
            return true
        case "g":
            onPreviewGlassPanel()
            return true
        case "h":
            onOpenFullHUD()
            return true
        case "r":
            onReloadBuddy()
            return true
        default:
            return false
        }
    }

    // MARK: - Dictation Submenu (Whisper Large v3 Turbo)

    private func rebuildDictationSubmenu() {
        dictationSubmenu.removeAllItems()
        let settings = state.dictationSettings
        let hook = state.dictationSettingsHook

        // Status header
        let modelStatusText: String = switch state.dictationModelStatus {
        case .ready(let variant, _):
            "Model Ready: \(variant.shortLabel)"
        case .downloading(let variant, let progress, _, _):
            "Downloading \(variant.shortLabel) (\(Int((progress * 100).rounded()))%)"
        case .notDownloaded(let variant):
            "Model Not Downloaded: \(variant.shortLabel) (downloads on first use)"
        case .error(let msg):
            "Model Error: \(msg)"
        }
        let latencyPart = state.lastDictationLatencyMs.map { " · Last: \($0) ms" } ?? ""
        let header = NSMenuItem(title: "\(modelStatusText)\(latencyPart)", action: nil, keyEquivalent: "")
        header.isEnabled = false
        dictationSubmenu.addItem(header)
        dictationSubmenu.addItem(.separator())

        // Hotkey submenu
        let hotkeyMenu = NSMenu()
        for option in DictationHotkey.allCases {
            let item = NSMenuItem(title: option.displayName, action: #selector(handleSelectDictationHotkey(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = option.rawValue
            item.state = settings.hotkey == option ? .on : .off
            hotkeyMenu.addItem(item)
        }
        let hotkeyRoot = NSMenuItem(title: "Hotkey: \(settings.hotkey.shortBadge)", action: nil, keyEquivalent: "")
        hotkeyRoot.submenu = hotkeyMenu
        dictationSubmenu.addItem(hotkeyRoot)

        // Activation mode submenu
        let modeMenu = NSMenu()
        for mode in DictationActivationMode.allCases {
            let item = NSMenuItem(title: mode.displayName, action: #selector(handleSelectDictationMode(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = mode.rawValue
            item.state = settings.activationMode == mode ? .on : .off
            modeMenu.addItem(item)
        }
        let modeRoot = NSMenuItem(title: "Mode: \(settings.activationMode.displayName)", action: nil, keyEquivalent: "")
        modeRoot.submenu = modeMenu
        dictationSubmenu.addItem(modeRoot)

        // Language submenu (Auto / DE / EN / TR)
        let langMenu = NSMenu()
        for lang in DictationLanguage.allCases {
            let item = NSMenuItem(title: lang.displayName, action: #selector(handleSelectDictationLanguage(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = lang.rawValue
            item.state = settings.language == lang ? .on : .off
            langMenu.addItem(item)
        }
        let langRoot = NSMenuItem(title: "Language: \(settings.language.displayName)", action: nil, keyEquivalent: "")
        langRoot.submenu = langMenu
        dictationSubmenu.addItem(langRoot)

        // Model variant submenu
        let modelMenu = NSMenu()
        let descriptors = hook?.availableModels() ?? []
        for variant in WhisperModelVariant.allCases {
            let installed = descriptors.first(where: { $0.variant == variant })?.isInstalled ?? false
            let suffix = installed ? " ✓" : " (Download)"
            let item = NSMenuItem(title: "\(variant.displayName)\(suffix)", action: #selector(handleSelectDictationModel(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = variant.rawValue
            item.state = settings.modelVariant == variant ? .on : .off
            modelMenu.addItem(item)
        }
        modelMenu.addItem(.separator())
        if state.dictationModelStatus.isDownloading {
            let cancelDl = NSMenuItem(title: "Cancel Model Download", action: #selector(handleCancelDictationDownload), keyEquivalent: "")
            cancelDl.target = self
            modelMenu.addItem(cancelDl)
        } else {
            let downloadNow = NSMenuItem(
                title: "Download \(settings.modelVariant.shortLabel) Now",
                action: #selector(handleDownloadDictationModelNow),
                keyEquivalent: ""
            )
            downloadNow.target = self
            modelMenu.addItem(downloadNow)
        }
        let unloadItem = NSMenuItem(title: "Unload Whisper from GPU Memory", action: #selector(handleUnloadDictationModel), keyEquivalent: "")
        unloadItem.target = self
        modelMenu.addItem(unloadItem)
        let modelRoot = NSMenuItem(title: "Model: \(settings.modelVariant.shortLabel)", action: nil, keyEquivalent: "")
        modelRoot.submenu = modelMenu
        dictationSubmenu.addItem(modelRoot)

        // Paste method submenu
        let pasteMenu = NSMenu()
        for method in DictationPasteMethod.allCases {
            let item = NSMenuItem(title: method.displayName, action: #selector(handleSelectDictationPasteMethod(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = method.rawValue
            item.state = settings.pasteMethod == method ? .on : .off
            pasteMenu.addItem(item)
        }
        pasteMenu.addItem(.separator())
        let restoreItem = NSMenuItem(
            title: "Restore Previous Clipboard After Paste",
            action: #selector(handleToggleDictationClipboardRestore),
            keyEquivalent: ""
        )
        restoreItem.target = self
        restoreItem.state = settings.clipboardHandling == .restorePrevious ? .on : .off
        pasteMenu.addItem(restoreItem)

        let trailingSpaceItem = NSMenuItem(
            title: "Append Trailing Space",
            action: #selector(handleToggleDictationTrailingSpace),
            keyEquivalent: ""
        )
        trailingSpaceItem.target = self
        trailingSpaceItem.state = settings.appendTrailingSpace ? .on : .off
        pasteMenu.addItem(trailingSpaceItem)

        let autoSubmitItem = NSMenuItem(
            title: "Press Return After Paste",
            action: #selector(handleToggleDictationAutoSubmit),
            keyEquivalent: ""
        )
        autoSubmitItem.target = self
        autoSubmitItem.state = settings.autoSubmitReturn ? .on : .off
        pasteMenu.addItem(autoSubmitItem)

        let pasteRoot = NSMenuItem(title: "Insert Method: \(settings.pasteMethod.displayName)", action: nil, keyEquivalent: "")
        pasteRoot.submenu = pasteMenu
        dictationSubmenu.addItem(pasteRoot)

        dictationSubmenu.addItem(.separator())

        // Feature toggles
        let vadItem = NSMenuItem(
            title: "Voice Activity Detection (Trim Silence)",
            action: #selector(handleToggleDictationVAD),
            keyEquivalent: ""
        )
        vadItem.target = self
        vadItem.state = settings.vadEnabled ? .on : .off
        dictationSubmenu.addItem(vadItem)

        let wakeItem = NSMenuItem(
            title: "Route \"Hey BIP, ...\" to BIP Agent",
            action: #selector(handleToggleDictationWakeWord),
            keyEquivalent: ""
        )
        wakeItem.target = self
        wakeItem.state = settings.bibWakeWordRoutingEnabled ? .on : .off
        dictationSubmenu.addItem(wakeItem)

        let fillerItem = NSMenuItem(
            title: "Filter Filler Words (uh, um, ähm)",
            action: #selector(handleToggleDictationFillers),
            keyEquivalent: ""
        )
        fillerItem.target = self
        fillerItem.state = settings.filterFillerWords ? .on : .off
        dictationSubmenu.addItem(fillerItem)

        dictationSubmenu.addItem(.separator())

        // Recent Dictations history submenu
        let historyMenu = NSMenu()
        let entries = hook?.history ?? []
        if entries.isEmpty {
            let emptyItem = NSMenuItem(title: "No dictations yet", action: nil, keyEquivalent: "")
            emptyItem.isEnabled = false
            historyMenu.addItem(emptyItem)
        } else {
            for entry in entries.prefix(12) {
                let appPrefix = entry.targetAppName.map { "[\($0)] " } ?? ""
                let title = "\(appPrefix)\(entry.menuPreview(maxLength: 46)) (\(entry.endToEndMs) ms)"
                let item = NSMenuItem(title: title, action: #selector(handleCopyDictationHistoryEntry(_:)), keyEquivalent: "")
                item.target = self
                item.representedObject = entry.id.uuidString
                historyMenu.addItem(item)
            }
            historyMenu.addItem(.separator())
            let clearItem = NSMenuItem(title: "Clear Dictation History", action: #selector(handleClearDictationHistory), keyEquivalent: "")
            clearItem.target = self
            historyMenu.addItem(clearItem)
        }
        let historyRoot = NSMenuItem(
            title: "Recent Dictations (\(entries.count))",
            action: nil,
            keyEquivalent: ""
        )
        historyRoot.submenu = historyMenu
        dictationSubmenu.addItem(historyRoot)
    }

    // MARK: - Menu Actions

    @objc private func handleAskPlovik() { onAskPlovik() }
    @objc private func handleTalkMicTapped() { onTalkMicTapped() }
    @objc private func handleDictationMenuToggle() { onDictationMenuToggle() }
    @objc private func handleSelectDictationHotkey(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String, let hotkey = DictationHotkey(rawValue: raw) else { return }
        state.dictationSettingsHook?.updateSettings { $0.hotkey = hotkey }
    }
    @objc private func handleSelectDictationMode(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String, let mode = DictationActivationMode(rawValue: raw) else { return }
        state.dictationSettingsHook?.updateSettings { $0.activationMode = mode }
    }
    @objc private func handleSelectDictationLanguage(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String, let lang = DictationLanguage(rawValue: raw) else { return }
        state.dictationSettingsHook?.updateSettings { $0.language = lang }
    }
    @objc private func handleSelectDictationModel(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String, let variant = WhisperModelVariant(rawValue: raw) else { return }
        state.dictationSettingsHook?.updateSettings { $0.modelVariant = variant }
    }
    @objc private func handleDownloadDictationModelNow() {
        Task { @MainActor [weak self] in
            _ = try? await self?.state.dictationSettingsHook?.ensureSelectedModelDownloaded()
        }
    }
    @objc private func handleCancelDictationDownload() {
        state.dictationSettingsHook?.cancelModelDownload()
    }
    @objc private func handleUnloadDictationModel() {
        Task { @MainActor [weak self] in
            await self?.state.dictationSettingsHook?.unloadWhisperEngine()
        }
    }
    @objc private func handleSelectDictationPasteMethod(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String, let method = DictationPasteMethod(rawValue: raw) else { return }
        state.dictationSettingsHook?.updateSettings { $0.pasteMethod = method }
    }
    @objc private func handleToggleDictationClipboardRestore() {
        state.dictationSettingsHook?.updateSettings {
            $0.clipboardHandling = $0.clipboardHandling == .restorePrevious ? .keepTranscript : .restorePrevious
        }
    }
    @objc private func handleToggleDictationTrailingSpace() {
        state.dictationSettingsHook?.updateSettings { $0.appendTrailingSpace.toggle() }
    }
    @objc private func handleToggleDictationAutoSubmit() {
        state.dictationSettingsHook?.updateSettings { $0.autoSubmitReturn.toggle() }
    }
    @objc private func handleToggleDictationVAD() {
        state.dictationSettingsHook?.updateSettings { $0.vadEnabled.toggle() }
    }
    @objc private func handleToggleDictationWakeWord() {
        state.dictationSettingsHook?.updateSettings { $0.bibWakeWordRoutingEnabled.toggle() }
    }
    @objc private func handleToggleDictationFillers() {
        state.dictationSettingsHook?.updateSettings { $0.filterFillerWords.toggle() }
    }
    @objc private func handleCopyDictationHistoryEntry(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String, let id = UUID(uuidString: raw) else { return }
        state.dictationSettingsHook?.copyHistoryEntry(id)
    }
    @objc private func handleClearDictationHistory() {
        state.dictationSettingsHook?.clearHistory()
    }
    @objc private func handleToggleVoiceOutput() { onToggleVoiceOutput() }
    @objc private func handleToggleSpicyMode() { onToggleSpicyMode() }
    @objc private func handleToggleCompareMode() { onToggleCompareMode() }
    @objc private func handlePreviewCompare() { onPreviewCompare() }
    @objc private func handleResetCompareScoreboard() { onResetCompareScoreboard() }
    @objc private func handleToggleBuddy() { onToggleBuddy() }
    @objc private func handleSelectBrainMode(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String,
              let mode = BibBrainMode(rawValue: raw) else { return }
        onSelectBrainMode(mode)
    }
    @objc private func handleSelectNotchDock() { onSelectDockMode(.notch) }
    @objc private func handleFloatBuddyOutsideNotch() { onFloatBuddyOutsideNotch() }
    @objc private func handleSelectFloatingWindow() { onSelectDockMode(.floating) }
    @objc private func handleToggleSimulateNotch() { onToggleSimulateNotch() }
    @objc private func handleToggleScreenEdgeGlow() {
        state.isScreenEdgeGlowEnabled.toggle()
        state.onScreenEdgeGlowPreferenceDidChange?(state.isScreenEdgeGlowEnabled)
    }
    @objc private func handleToggleNotchExpand() { onToggleNotchExpand() }
    @objc private func handleSelectNotchEdge(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String, let edge = NotchEdge(rawValue: raw) else { return }
        onSelectNotchEdge(edge)
    }
    @objc private func handleCycleDemoBeam() { onCycleDemoBeam() }
    @objc private func handlePreviewTeachGuide() { onPreviewTeachGuide() }
    @objc private func handlePreviewLassoDemo() { onPreviewLassoDemo() }
    @objc private func handlePreviewGlassPanel() { onPreviewGlassPanel() }
    @objc private func handleAdvanceTeachStep() { onAdvanceTeachStep() }
    @objc private func handleClearBeam() { onClearBeam() }
    @objc private func handleOpenFullHUD() { onOpenFullHUD() }
    @objc private func handleOpenWebHUD() { onOpenWebHUD() }
    @objc private func handleOpenSettings() { onOpenSettings() }
    @objc private func handleReloadBuddy() { onReloadBuddy() }
    @objc private func handleResetPosition() { onResetBuddyPosition() }
    @objc private func handleQuit() { NSApplication.shared.terminate(nil) }
}
