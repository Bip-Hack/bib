import AppKit
import BipOverlayCore

/// Metrics of the Bip menu, modeled on the system's own menu bar modules (Wi-Fi, Focus, Display).
@MainActor
enum MenuMetrics {
    static let width: CGFloat = 288.0
    /// Leading and trailing inset of row content.
    static let inset: CGFloat = 14.0
    static let rowHeight: CGFloat = 24.0
    static let iconRowHeight: CGFloat = 34.0
    static let statusRowHeight: CGFloat = 42.0
    static let headerHeight: CGFloat = 30.0
    static let sectionHeaderHeight: CGFloat = 22.0
    static let circleSize: CGFloat = 26.0
    static let iconGap: CGFloat = 9.0
    static let hoverInset: CGFloat = 5.0
    static let hoverRadius: CGFloat = 6.0
    /// Vertical padding `NSMenu` adds above the first and below the last item.
    static let menuPadding: CGFloat = 5.0
    static let separatorHeight: CGFloat = 11.0
}

/// A label whose intrinsic width is a whole number of points with a little slack. A trailing label that
/// lands on a half-point origin would otherwise be measured a hair too narrow and lose its last characters.
@MainActor
private final class MenuLabel: NSTextField {
    override var intrinsicContentSize: NSSize {
        let size = super.intrinsicContentSize
        return NSSize(width: size.width.rounded(.up) + 2.0, height: size.height)
    }
}

@MainActor
private func menuLabel(
    size: CGFloat = NSFont.systemFontSize,
    weight: NSFont.Weight = .regular,
    color: NSColor = .labelColor,
    tabularDigits: Bool = false,
    trailing: Bool = false
) -> NSTextField {
    let label = MenuLabel(labelWithString: "")
    label.alignment = trailing ? .right : .left
    label.font = tabularDigits
        ? .monospacedDigitSystemFont(ofSize: size, weight: weight)
        : .systemFont(ofSize: size, weight: weight)
    label.textColor = color
    label.lineBreakMode = .byTruncatingTail
    label.translatesAutoresizingMaskIntoConstraints = false
    return label
}

// MARK: - Row Base

/// One row of the menu. Rows with `onClick` get the soft hover highlight of the system modules.
@MainActor
class MenuRowView: NSView {
    var onClick: (@MainActor () -> Void)?
    /// Toggles keep the menu open, like the system's own modules; commands close it.
    var closesMenuOnClick = true

    private var isHovering = false
    private var hoverArea: NSTrackingArea?

    init(height: CGFloat) {
        super.init(frame: NSRect(x: 0.0, y: 0.0, width: MenuMetrics.width, height: height))
        autoresizingMask = [.width]
        build()
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("Menu rows are created in code")
    }

    /// Subclasses add their subviews here.
    func build() {}

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let hoverArea {
            removeTrackingArea(hoverArea)
        }
        // `.activeAlways`: the overlay process is never the active app.
        let area = NSTrackingArea(
            rect: .zero,
            options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(area)
        hoverArea = area
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        setHovering(false) // a click closes the menu without a mouseExited
    }

    override func mouseEntered(with event: NSEvent) {
        setHovering(true)
    }

    override func mouseExited(with event: NSEvent) {
        setHovering(false)
    }

    private func setHovering(_ hovering: Bool) {
        guard hovering != isHovering else { return }
        isHovering = hovering
        needsDisplay = true
    }

    override func draw(_ dirtyRect: NSRect) {
        guard onClick != nil, isHovering || (enclosingMenuItem?.isHighlighted ?? false) else { return }
        NSColor.quaternaryLabelColor.setFill()
        NSBezierPath(
            roundedRect: bounds.insetBy(dx: MenuMetrics.hoverInset, dy: 0.0),
            xRadius: MenuMetrics.hoverRadius,
            yRadius: MenuMetrics.hoverRadius
        ).fill()
    }

    override func mouseUp(with event: NSEvent) {
        guard let onClick, bounds.contains(convert(event.locationInWindow, from: nil)) else { return }
        if closesMenuOnClick {
            enclosingMenuItem?.menu?.cancelTracking()
        }
        onClick()
    }
}

// MARK: - Circle Icon

/// The round glyph of a system module row: tinted when on, quiet gray when off.
@MainActor
final class MenuCircleIcon: NSView {
    private let imageView = NSImageView()
    private var fill: NSColor?
    private var isBuilt = false

    override var intrinsicContentSize: NSSize {
        NSSize(width: MenuMetrics.circleSize, height: MenuMetrics.circleSize)
    }

    /// - Parameter fill: Circle color; `nil` draws the inactive gray circle.
    func set(symbol: String, fill: NSColor?) {
        if !isBuilt {
            isBuilt = true
            translatesAutoresizingMaskIntoConstraints = false
            imageView.translatesAutoresizingMaskIntoConstraints = false
            imageView.symbolConfiguration = NSImage.SymbolConfiguration(pointSize: 12.5, weight: .medium)
            imageView.imageScaling = .scaleNone
            addSubview(imageView)
            NSLayoutConstraint.activate([
                imageView.centerXAnchor.constraint(equalTo: centerXAnchor),
                imageView.centerYAnchor.constraint(equalTo: centerYAnchor),
            ])
        }
        imageView.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
        imageView.contentTintColor = fill == nil ? .labelColor : .white
        self.fill = fill
        needsDisplay = true
    }

    override func draw(_ dirtyRect: NSRect) {
        (fill ?? NSColor.labelColor.withAlphaComponent(0.14)).setFill()
        NSBezierPath(ovalIn: bounds).fill()
    }
}

@MainActor
private enum MenuColors {
    static let emeraldFill = NSColor(srgbRed: 0.06, green: 0.73, blue: 0.51, alpha: 1.0)
    static let emeraldText = NSColor(name: nil) { appearance in
        let isDark = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        return isDark
            ? NSColor(srgbRed: 0.20, green: 0.85, blue: 0.60, alpha: 1.0)
            : NSColor(srgbRed: 0.02, green: 0.58, blue: 0.40, alpha: 1.0)
    }
    static let emeraldPillFill = NSColor(name: nil) { appearance in
        let isDark = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        return isDark
            ? NSColor(srgbRed: 0.06, green: 0.73, blue: 0.51, alpha: 0.22)
            : NSColor(srgbRed: 0.06, green: 0.73, blue: 0.51, alpha: 0.14)
    }
    static let emeraldPillBorder = NSColor(name: nil) { appearance in
        let isDark = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        return isDark
            ? NSColor(srgbRed: 0.20, green: 0.85, blue: 0.60, alpha: 0.48)
            : NSColor(srgbRed: 0.02, green: 0.58, blue: 0.40, alpha: 0.35)
    }
}

/// Compact emerald status pill shown in the header while Hands-Free Mode is active.
@MainActor
private final class HandsFreeStatusPill: NSView {
    private let dotView = NSView()
    private let label = menuLabel(size: 10.5, weight: .semibold, color: MenuColors.emeraldText)

    init() {
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        wantsLayer = true
        layer?.cornerRadius = 9.0
        layer?.borderWidth = 0.75

        dotView.translatesAutoresizingMaskIntoConstraints = false
        dotView.wantsLayer = true
        dotView.layer?.cornerRadius = 2.5

        label.setContentHuggingPriority(.required, for: .horizontal)
        label.setContentCompressionResistancePriority(.required, for: .horizontal)

        addSubview(dotView)
        addSubview(label)
        NSLayoutConstraint.activate([
            heightAnchor.constraint(equalToConstant: 18.0),
            dotView.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 6.5),
            dotView.centerYAnchor.constraint(equalTo: centerYAnchor),
            dotView.widthAnchor.constraint(equalToConstant: 5.0),
            dotView.heightAnchor.constraint(equalToConstant: 5.0),
            label.leadingAnchor.constraint(equalTo: dotView.trailingAnchor, constant: 4.5),
            label.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -7.0),
            label.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("HandsFreeStatusPill is created in code")
    }

    func update(text: String?) {
        guard let text, !text.isEmpty else {
            isHidden = true
            return
        }
        isHidden = false
        label.stringValue = text
        needsDisplay = true
    }

    override func updateLayer() {
        layer?.backgroundColor = MenuColors.emeraldPillFill.cgColor
        layer?.borderColor = MenuColors.emeraldPillBorder.cgColor
        dotView.layer?.backgroundColor = MenuColors.emeraldFill.cgColor
    }

    override var wantsUpdateLayer: Bool { true }
}

// MARK: - Rows

/// `Bip` and the master switch, like the first row of the Wi-Fi or Bluetooth menu.
@MainActor
final class MenuHeaderRow: MenuRowView {
    var onToggle: (@MainActor (Bool) -> Void)?

    private let titleLabel = menuLabel(weight: .bold)
    private let handsFreePill = HandsFreeStatusPill()
    private let toggle = NSSwitch()

    override func build() {
        toggle.controlSize = .small
        toggle.target = self
        toggle.action = #selector(toggled(_:))
        toggle.translatesAutoresizingMaskIntoConstraints = false
        handsFreePill.isHidden = true
        addSubview(titleLabel)
        addSubview(handsFreePill)
        addSubview(toggle)
        NSLayoutConstraint.activate([
            titleLabel.leadingAnchor.constraint(equalTo: leadingAnchor, constant: MenuMetrics.inset),
            titleLabel.centerYAnchor.constraint(equalTo: centerYAnchor),
            handsFreePill.leadingAnchor.constraint(equalTo: titleLabel.trailingAnchor, constant: 8.0),
            handsFreePill.centerYAnchor.constraint(equalTo: centerYAnchor),
            handsFreePill.trailingAnchor.constraint(lessThanOrEqualTo: toggle.leadingAnchor, constant: -8.0),
            toggle.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -MenuMetrics.inset),
            toggle.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
    }

    func update(title: String, isOn: Bool, handsFreeBadge: String? = nil) {
        titleLabel.stringValue = title
        handsFreePill.update(text: handsFreeBadge)
        toggle.state = isOn ? .on : .off
        toggle.setAccessibilityLabel(title)
    }

    @objc private func toggled(_ sender: NSSwitch) {
        onToggle?(sender.state == .on)
    }
}

/// What Bip is doing and the privacy proof: a tinted circle, two lines and the latest latency.
@MainActor
final class MenuStatusRow: MenuRowView {
    private let icon = MenuCircleIcon()
    private let titleLabel = menuLabel()
    private let subtitleLabel = menuLabel(size: NSFont.smallSystemFontSize, color: .secondaryLabelColor, tabularDigits: true)
    private let trailingLabel = menuLabel(color: .secondaryLabelColor, tabularDigits: true, trailing: true)

    override func build() {
        let text = NSStackView(views: [titleLabel, subtitleLabel])
        text.orientation = .vertical
        text.alignment = .leading
        text.spacing = 1.0
        text.translatesAutoresizingMaskIntoConstraints = false
        trailingLabel.setContentCompressionResistancePriority(.required, for: .horizontal)
        trailingLabel.setContentHuggingPriority(.required, for: .horizontal)

        icon.set(symbol: "lock.fill", fill: nil)
        for view in [icon, text, trailingLabel] {
            addSubview(view)
        }
        NSLayoutConstraint.activate([
            icon.leadingAnchor.constraint(equalTo: leadingAnchor, constant: MenuMetrics.inset),
            icon.centerYAnchor.constraint(equalTo: centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: MenuMetrics.circleSize),
            icon.heightAnchor.constraint(equalToConstant: MenuMetrics.circleSize),
            text.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: MenuMetrics.iconGap),
            text.centerYAnchor.constraint(equalTo: centerYAnchor),
            text.trailingAnchor.constraint(lessThanOrEqualTo: trailingLabel.leadingAnchor, constant: -10.0),
            trailingLabel.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -MenuMetrics.inset),
            trailingLabel.firstBaselineAnchor.constraint(equalTo: titleLabel.firstBaselineAnchor),
        ])
    }

    func update(_ model: MenuBarPresentation) {
        titleLabel.stringValue = model.stateText
        subtitleLabel.stringValue = model.privacyText
        trailingLabel.stringValue = model.latencyBadge ?? ""
        toolTip = model.latencyDetail

        switch model.tone {
        case .ready:
            // Green only while nothing has left the Mac this session.
            if model.isPrivacyClean {
                icon.set(symbol: "lock.fill", fill: .systemGreen)
            } else {
                icon.set(symbol: "lock.open.fill", fill: .systemOrange)
            }
        case .active: icon.set(symbol: "waveform", fill: .controlAccentColor)
        case .cloud: icon.set(symbol: "cloud.fill", fill: .systemPurple)
        case .blocked: icon.set(symbol: "lock.shield.fill", fill: .systemRed)
        case .waiting: icon.set(symbol: "ellipsis", fill: nil)
        case .paused: icon.set(symbol: "pause.fill", fill: nil)
        }
    }
}

/// A circle-icon row that switches something on and off in place (Dark Mode, Night Shift, a Focus).
@MainActor
final class MenuToggleRow: MenuRowView {
    private let icon = MenuCircleIcon()
    private let titleLabel = menuLabel()
    private var symbol = ""

    convenience init(symbol: String, title: String) {
        self.init(height: MenuMetrics.iconRowHeight)
        self.symbol = symbol
        closesMenuOnClick = false
        titleLabel.stringValue = title
        setAccessibilityElement(true)
        setAccessibilityRole(.checkBox)
        setAccessibilityLabel(title)
        update(isOn: false)
    }

    override func build() {
        addSubview(icon)
        addSubview(titleLabel)
        NSLayoutConstraint.activate([
            icon.leadingAnchor.constraint(equalTo: leadingAnchor, constant: MenuMetrics.inset),
            icon.centerYAnchor.constraint(equalTo: centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: MenuMetrics.circleSize),
            icon.heightAnchor.constraint(equalToConstant: MenuMetrics.circleSize),
            titleLabel.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: MenuMetrics.iconGap),
            titleLabel.centerYAnchor.constraint(equalTo: centerYAnchor),
            titleLabel.trailingAnchor.constraint(lessThanOrEqualTo: trailingAnchor, constant: -MenuMetrics.inset),
        ])
    }

    func update(isOn: Bool) {
        icon.set(symbol: symbol, fill: isOn ? .controlAccentColor : nil)
        setAccessibilityValue(isOn)
    }
}

/// Native macOS two-line toggle row for Hands-Free Mode (`always_listen`):
/// vibrant emerald icon + `"Listening continuously"` when ON, quiet subtitle `"Talk without Hey Bip"` when OFF.
@MainActor
final class MenuHandsFreeRow: MenuRowView {
    var onToggle: (@MainActor (Bool) -> Void)?

    private let icon = MenuCircleIcon()
    private let titleLabel = menuLabel()
    private let subtitleLabel = menuLabel(size: NSFont.smallSystemFontSize, color: .secondaryLabelColor)
    private let toggle = NSSwitch()

    override func build() {
        closesMenuOnClick = false
        titleLabel.stringValue = "Hands-Free Mode"
        subtitleLabel.stringValue = "Talk without Hey Bip"

        let text = NSStackView(views: [titleLabel, subtitleLabel])
        text.orientation = .vertical
        text.alignment = .leading
        text.spacing = 1.0
        text.translatesAutoresizingMaskIntoConstraints = false

        toggle.controlSize = .small
        toggle.target = self
        toggle.action = #selector(toggled(_:))
        toggle.translatesAutoresizingMaskIntoConstraints = false
        toggle.setAccessibilityLabel("Hands-Free Mode")

        icon.set(symbol: "waveform.and.mic", fill: nil)
        setAccessibilityElement(true)
        setAccessibilityRole(.checkBox)
        setAccessibilityLabel("Hands-Free Mode")

        for view in [icon, text, toggle] {
            addSubview(view)
        }
        NSLayoutConstraint.activate([
            icon.leadingAnchor.constraint(equalTo: leadingAnchor, constant: MenuMetrics.inset),
            icon.centerYAnchor.constraint(equalTo: centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: MenuMetrics.circleSize),
            icon.heightAnchor.constraint(equalToConstant: MenuMetrics.circleSize),
            text.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: MenuMetrics.iconGap),
            text.centerYAnchor.constraint(equalTo: centerYAnchor),
            text.trailingAnchor.constraint(lessThanOrEqualTo: toggle.leadingAnchor, constant: -10.0),
            toggle.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -MenuMetrics.inset),
            toggle.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
    }

    func update(isOn: Bool, subtitle: String) {
        icon.set(symbol: "waveform.and.mic", fill: isOn ? MenuColors.emeraldFill : nil)
        subtitleLabel.stringValue = subtitle
        subtitleLabel.font = .systemFont(ofSize: NSFont.smallSystemFontSize, weight: isOn ? .medium : .regular)
        subtitleLabel.textColor = isOn ? MenuColors.emeraldText : .secondaryLabelColor
        toggle.state = isOn ? .on : .off
        setAccessibilityValue(isOn)
        toolTip = isOn
            ? "Hands-Free Mode is active: Bip listens continuously without saying Hey Bip"
            : "Click to enable continuous hands-free voice listening without Hey Bip"
    }

    @objc private func toggled(_ sender: NSSwitch) {
        onToggle?(sender.state == .on)
    }
}

/// Native macOS two-line toggle row for Wandering Pet:
/// `"Walks & naps when idle"` when ON, `"Pinned to corner"` when OFF.
@MainActor
final class MenuWanderingPetRow: MenuRowView {
    var onToggle: (@MainActor (Bool) -> Void)?

    private let icon = MenuCircleIcon()
    private let titleLabel = menuLabel()
    private let subtitleLabel = menuLabel(size: NSFont.smallSystemFontSize, color: .secondaryLabelColor)
    private let toggle = NSSwitch()

    override func build() {
        closesMenuOnClick = false
        titleLabel.stringValue = "Wandering Pet"
        subtitleLabel.stringValue = "Walks & naps when idle"

        let text = NSStackView(views: [titleLabel, subtitleLabel])
        text.orientation = .vertical
        text.alignment = .leading
        text.spacing = 1.0
        text.translatesAutoresizingMaskIntoConstraints = false

        toggle.controlSize = .small
        toggle.target = self
        toggle.action = #selector(toggled(_:))
        toggle.translatesAutoresizingMaskIntoConstraints = false
        toggle.setAccessibilityLabel("Wandering Pet")

        icon.set(symbol: "pawprint.fill", fill: .controlAccentColor)
        setAccessibilityElement(true)
        setAccessibilityRole(.checkBox)
        setAccessibilityLabel("Wandering Pet")

        for view in [icon, text, toggle] {
            addSubview(view)
        }
        NSLayoutConstraint.activate([
            icon.leadingAnchor.constraint(equalTo: leadingAnchor, constant: MenuMetrics.inset),
            icon.centerYAnchor.constraint(equalTo: centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: MenuMetrics.circleSize),
            icon.heightAnchor.constraint(equalToConstant: MenuMetrics.circleSize),
            text.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: MenuMetrics.iconGap),
            text.centerYAnchor.constraint(equalTo: centerYAnchor),
            text.trailingAnchor.constraint(lessThanOrEqualTo: toggle.leadingAnchor, constant: -10.0),
            toggle.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -MenuMetrics.inset),
            toggle.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
    }

    func update(isOn: Bool, subtitle: String) {
        icon.set(symbol: "pawprint.fill", fill: isOn ? .controlAccentColor : nil)
        subtitleLabel.stringValue = subtitle
        toggle.state = isOn ? .on : .off
        setAccessibilityValue(isOn)
        toolTip = isOn
            ? "Bip walks along the bottom of the screen and naps when idle"
            : "Bip stays pinned cleanly in the corner until dragged"
    }

    @objc private func toggled(_ sender: NSSwitch) {
        onToggle?(sender.state == .on)
    }
}

/// The primary action: an accent circle, a title and its global shortcut (`Listen Now … ⌥B`).
@MainActor
final class MenuActionRow: MenuRowView {
    private let icon = MenuCircleIcon()
    private let titleLabel = menuLabel()
    private let shortcutLabel = menuLabel(color: .secondaryLabelColor, trailing: true)

    convenience init(symbol: String, title: String, shortcut: String) {
        self.init(height: MenuMetrics.iconRowHeight)
        icon.set(symbol: symbol, fill: .controlAccentColor)
        titleLabel.stringValue = title
        shortcutLabel.stringValue = shortcut
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel(title)
    }

    override func build() {
        shortcutLabel.setContentCompressionResistancePriority(.required, for: .horizontal)
        for view in [icon, titleLabel, shortcutLabel] {
            addSubview(view)
        }
        NSLayoutConstraint.activate([
            icon.leadingAnchor.constraint(equalTo: leadingAnchor, constant: MenuMetrics.inset),
            icon.centerYAnchor.constraint(equalTo: centerYAnchor),
            icon.widthAnchor.constraint(equalToConstant: MenuMetrics.circleSize),
            icon.heightAnchor.constraint(equalToConstant: MenuMetrics.circleSize),
            titleLabel.leadingAnchor.constraint(equalTo: icon.trailingAnchor, constant: MenuMetrics.iconGap),
            titleLabel.centerYAnchor.constraint(equalTo: centerYAnchor),
            titleLabel.trailingAnchor.constraint(lessThanOrEqualTo: shortcutLabel.leadingAnchor, constant: -10.0),
            shortcutLabel.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -MenuMetrics.inset),
            shortcutLabel.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
    }
}

/// Title on the left, a quiet value on the right (`Model … Distil Qwen3.5 2B Q4`, `Volume 25% … 14 ms`).
@MainActor
final class MenuValueRow: MenuRowView {
    private let titleLabel = menuLabel()
    private let valueLabel = menuLabel(color: .secondaryLabelColor, tabularDigits: true, trailing: true)

    convenience init(title: String) {
        self.init(height: MenuMetrics.rowHeight)
        titleLabel.stringValue = title
    }

    override func build() {
        titleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        valueLabel.setContentCompressionResistancePriority(.required, for: .horizontal)
        valueLabel.setContentHuggingPriority(.required, for: .horizontal)
        addSubview(titleLabel)
        addSubview(valueLabel)
        NSLayoutConstraint.activate([
            titleLabel.leadingAnchor.constraint(equalTo: leadingAnchor, constant: MenuMetrics.inset),
            titleLabel.centerYAnchor.constraint(equalTo: centerYAnchor),
            titleLabel.trailingAnchor.constraint(lessThanOrEqualTo: valueLabel.leadingAnchor, constant: -12.0),
            valueLabel.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -MenuMetrics.inset),
            valueLabel.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
    }

    func update(title: String? = nil, value: String, valueColor: NSColor = .secondaryLabelColor) {
        if let title {
            titleLabel.stringValue = title
        }
        valueLabel.stringValue = value
        valueLabel.textColor = valueColor
    }
}

@MainActor
final class MenuSectionHeaderRow: MenuRowView {
    private let titleLabel = menuLabel(size: NSFont.smallSystemFontSize, weight: .semibold, color: .secondaryLabelColor)

    convenience init(title: String) {
        self.init(height: MenuMetrics.sectionHeaderHeight)
        titleLabel.stringValue = title
    }

    override func build() {
        addSubview(titleLabel)
        NSLayoutConstraint.activate([
            titleLabel.leadingAnchor.constraint(equalTo: leadingAnchor, constant: MenuMetrics.inset),
            titleLabel.centerYAnchor.constraint(equalTo: centerYAnchor, constant: 1.0),
        ])
    }
}

/// A plain command, optionally with its key equivalent on the right.
@MainActor
final class MenuCommandRow: MenuRowView {
    private let titleLabel = menuLabel()
    private let shortcutLabel = menuLabel(color: .secondaryLabelColor, trailing: true)

    convenience init(title: String, shortcut: String = "") {
        self.init(height: MenuMetrics.rowHeight)
        titleLabel.stringValue = title
        shortcutLabel.stringValue = shortcut
    }

    override func build() {
        addSubview(titleLabel)
        addSubview(shortcutLabel)
        NSLayoutConstraint.activate([
            titleLabel.leadingAnchor.constraint(equalTo: leadingAnchor, constant: MenuMetrics.inset),
            titleLabel.centerYAnchor.constraint(equalTo: centerYAnchor),
            shortcutLabel.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -MenuMetrics.inset),
            shortcutLabel.centerYAnchor.constraint(equalTo: centerYAnchor),
        ])
    }
}

// MARK: - Menu Content

/// One slot of the menu: a row, or a separator when `view` is `nil`.
@MainActor
final class MenuElement {
    let view: MenuRowView?
    var isHidden = false

    init(_ view: MenuRowView?) {
        self.view = view
    }
}

/// All rows of the Bip menu in order. `MenuBarController` puts them into an `NSMenu`;
/// `SnapshotExporter` stacks the same rows offscreen.
@MainActor
final class BipMenuContent {
    let header = MenuHeaderRow(height: MenuMetrics.headerHeight)
    let listen = MenuActionRow(symbol: "mic.fill", title: "Listen Now", shortcut: GlobalHotkey.pushToTalk.display)
    let askBip = MenuActionRow(symbol: "sparkles", title: "Ask Bip…", shortcut: GlobalHotkey.commandBar.display)
    let status = MenuStatusRow(height: MenuMetrics.statusRowHeight)
    let modelRow = MenuValueRow(title: "Model")
    let voiceRow = MenuValueRow(title: "Voice")
    let handsFree = MenuHandsFreeRow(height: MenuMetrics.statusRowHeight)
    let mascot = MenuToggleRow(symbol: "face.smiling", title: "Desktop Mascot")
    let wanderingPet = MenuWanderingPetRow(height: MenuMetrics.statusRowHeight)
    let bubbles = MenuToggleRow(symbol: "text.bubble", title: "Speech Bubbles")
    let mascotStyle = MenuValueRow(title: "Mascot Style")
    let resetMascotPosition = MenuCommandRow(title: "Reset Mascot Position")
    let dashboard = MenuCommandRow(title: "Open chDB Dashboard")
    let demo = MenuCommandRow(title: "Run Demo Preview")
    let quit = MenuCommandRow(title: "Quit Bip", shortcut: "⌘Q")

    let elements: [MenuElement]
    private let feedChrome: [MenuElement]
    private let feedRows: [(element: MenuElement, row: MenuValueRow)]

    init() {
        mascotStyle.closesMenuOnClick = false
        mascotStyle.toolTip = "Click to switch between Blue Dot and Switchback"
        mascotStyle.setAccessibilityElement(true)
        mascotStyle.setAccessibilityRole(.button)
        mascotStyle.setAccessibilityLabel("Mascot Style")
        resetMascotPosition.toolTip = "Clear saved mascot position and return Bip to the bottom-right corner"
        resetMascotPosition.setAccessibilityElement(true)
        resetMascotPosition.setAccessibilityRole(.button)
        resetMascotPosition.setAccessibilityLabel("Reset Mascot Position")

        let feedSeparator = MenuElement(nil)
        let feedHeader = MenuElement(MenuSectionHeaderRow(title: "Recent Actions"))
        let rows = (0..<MenuBarViewModel.recentActionLimit).map { _ in MenuValueRow(title: "") }
        let rowElements = rows.map { MenuElement($0) }

        feedChrome = [feedSeparator, feedHeader]
        feedRows = Array(zip(rowElements, rows)).map { (element: $0.0, row: $0.1) }
        elements = [
            MenuElement(header),
            MenuElement(nil),
            MenuElement(listen),
            MenuElement(askBip),
            MenuElement(nil),
            MenuElement(status),
            MenuElement(modelRow),
            MenuElement(voiceRow),
            MenuElement(nil),
            MenuElement(handsFree),
            MenuElement(mascot),
            MenuElement(wanderingPet),
            MenuElement(bubbles),
            MenuElement(mascotStyle),
            MenuElement(resetMascotPosition),
            feedSeparator,
            feedHeader,
        ] + rowElements + [
            MenuElement(nil),
            MenuElement(dashboard),
            MenuElement(demo),
            MenuElement(nil),
            MenuElement(quit),
        ]
    }

    func apply(_ model: MenuBarPresentation) {
        header.update(title: model.title, isOn: model.isActive, handsFreeBadge: model.handsFreeHeaderBadge)
        status.update(model)
        modelRow.update(value: model.modelName)
        modelRow.toolTip = model.modelID
        voiceRow.update(value: model.voiceName)
        voiceRow.toolTip = model.voiceID
        handsFree.update(isOn: model.handsFreeEnabled, subtitle: model.handsFreeSubtitle)
        mascot.update(isOn: model.mascotEnabled)
        wanderingPet.update(isOn: model.wanderingPetEnabled, subtitle: model.wanderingPetSubtitle)
        bubbles.update(isOn: model.speechBubblesEnabled)
        mascotStyle.update(value: model.mascotStyleName)
        mascotStyle.setAccessibilityValue(model.mascotStyleName)

        for element in feedChrome {
            element.isHidden = model.recentActions.isEmpty
        }
        for (index, entry) in feedRows.enumerated() {
            guard index < model.recentActions.count else {
                entry.element.isHidden = true
                continue
            }
            let action = model.recentActions[index]
            let failed = action.outcome == .blocked || action.outcome == .error
            entry.row.update(title: action.label, value: action.msText, valueColor: failed ? .systemRed : .secondaryLabelColor)
            entry.element.isHidden = false
        }
    }
}
