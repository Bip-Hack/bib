import AppKit
import BipOverlayCore
import SwiftUI

/// Offscreen visual check (`BipOverlay --snapshot <dir>`): replays the mock choreography on a synthetic
/// clock and renders the real corner-dock view and the real menu rows to PNG sheets. No window, no screen, no focus:
/// it runs over SSH and on a locked Mac, so every mascot renderer can be eyeballed before a demo.
@MainActor
enum SnapshotExporter {
    private struct Capture {
        let label: String
        /// Seconds into the mock choreography.
        let at: TimeInterval
    }

    private static let captures: [Capture] = [
        Capture(label: "1 idle", at: -1.0),
        Capture(label: "2 listening", at: 0.95),
        Capture(label: "3 thinking", at: 1.45),
        Capture(label: "4 acting", at: 3.10),
        Capture(label: "5 speaking", at: 5.80),
        Capture(label: "6 blocked", at: 14.80),
        Capture(label: "acting · cloud", at: 17.60),
        Capture(label: "speaking · answer", at: 19.40),
    ]

    static func export(to directory: String, rendererID: String?) -> Int32 {
        let trimmed = directory.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty || trimmed.contains("\0") || trimmed.split(separator: "/").contains("..") {
            FileHandle.standardError.write(Data("snapshot: rejected unsafe directory path '\(directory)'\n".utf8))
            return 2
        }
        let directoryURL = URL(fileURLWithPath: (trimmed as NSString).expandingTildeInPath, isDirectory: true).standardizedFileURL
        do {
            try FileManager.default.createDirectory(at: directoryURL, withIntermediateDirectories: true)
        } catch {
            FileHandle.standardError.write(Data("snapshot: cannot create \(directoryURL.path): \(error.localizedDescription)\n".utf8))
            return 1
        }

        let screen = ScreenGeometry(size: CGSize(width: 1512, height: 982))
        let layout = MascotDockLayout()
        let viewModel = OverlayViewModel(
            config: LaunchConfig(mockMode: true, mascotRendererID: rendererID ?? BipMascotCatalog.defaultID),
            screen: screen
        )
        viewModel.updateMascotDock(eyeOrigin: layout.mascotCenter(in: screen), safeInsets: .zero)
        let pointerTracker = MascotPointerTracker(screenFrame: CGRect(x: 0, y: 0, width: 1512, height: 982))

        // The synthetic clock ends well before "now", so every rendered pose has finished its entrance blend.
        let steps = MockChoreography().steps(for: screen)
        let origin = Date().addingTimeInterval(-120.0)
        var elapsed: TimeInterval = 0.0
        var stepIndex = 0
        var nextStepAt = steps.first?.delayFromPrevious ?? 0.0
        var tiles: [(label: String, image: NSImage)] = []
        var menuStates: [(label: String, model: MenuBarPresentation, appearance: NSAppearance.Name)] = []
        let activeNotch = (rendererID ?? BipMascotCatalog.defaultID) == NotchEyesMascotRenderer.id
        var notchTiles: [(name: String, image: NSImage?)] = []

        for capture in captures {
            while elapsed < capture.at {
                elapsed = min(capture.at, elapsed + 0.05)
                while stepIndex < steps.count, nextStepAt <= elapsed {
                    viewModel.ingest(steps[stepIndex].event, at: origin.addingTimeInterval(nextStepAt))
                    stepIndex += 1
                    if stepIndex < steps.count {
                        nextStepAt += steps[stepIndex].delayFromPrevious
                    }
                }
                viewModel.tick(at: origin.addingTimeInterval(elapsed))
            }

            let dock = MascotDockView(
                viewModel: viewModel,
                layout: layout,
                rendererID: rendererID,
                pointerTracker: pointerTracker
            )
            .background(desktopBackdrop)
            if let image = render(dock) {
                tiles.append((capture.label, image))
            }

            if activeNotch {
                switch capture.label {
                case "1 idle":
                    notchTiles.append(("notch_docked_idle", notchScene(viewModel, style: .docked(body: notchBody.size, band: notchBand), pointerTracker: pointerTracker)))
                    notchTiles.append(("notch_drag_hint", notchScene(viewModel, style: .hint(body: notchBody.size, band: notchBand), pointerTracker: pointerTracker, draggedMascot: dock)))
                case "6 blocked":
                    notchTiles.append(("notch_docked_blocked", notchScene(viewModel, style: .docked(body: notchBody.size, band: notchBand), pointerTracker: pointerTracker)))
                    notchTiles.append(("notch_floating_blocked", render(dock)))
                default:
                    break
                }
            }

            switch capture.label {
            case "1 idle":
                menuStates.append(("Ready, before the first command", viewModel.menuPresentation, .darkAqua))
            case "5 speaking":
                menuStates.append(("Mid-turn", viewModel.menuPresentation, .darkAqua))
                menuStates.append(("Light mode", viewModel.menuPresentation, .aqua))
            case "6 blocked":
                menuStates.append(("Prompt injection blocked", viewModel.menuPresentation, .darkAqua))
            default:
                break
            }

        }

        let sheet = render(
            VStack(alignment: .leading, spacing: 10) {
                Text("Bip corner mascot · \(BipMascotCatalog.entry(id: rendererID).displayName) · all six states")
                    .font(.system(size: 15, weight: .bold, design: .rounded))
                    .foregroundStyle(Color.white)
                LazyVGrid(columns: Array(repeating: GridItem(.fixed(layout.panelSize.width), spacing: 10), count: 4), spacing: 10) {
                    ForEach(Array(tiles.enumerated()), id: \.offset) { _, tile in
                        VStack(spacing: 4) {
                            Image(nsImage: tile.image)
                                .resizable()
                                .frame(width: layout.panelSize.width, height: layout.panelSize.height)
                                .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                            Text(tile.label)
                                .font(.system(size: 12, weight: .semibold, design: .monospaced))
                                .foregroundStyle(Color.white.opacity(0.8))
                        }
                    }
                }
            }
            .padding(14)
            .background(Color(red: 0.06, green: 0.07, blue: 0.09))
        )

        let sheetURL = directoryURL.appendingPathComponent("mascot_states.png")
        guard tiles.count == captures.count, let sheet, write(sheet, to: sheetURL) else {
            FileHandle.standardError.write(Data("snapshot: rendering failed\n".utf8))
            return 1
        }
        let menuURL = directoryURL.appendingPathComponent("menu_states.png")
        guard MenuSnapshotSheet.write(menuStates, to: menuURL) else {
            FileHandle.standardError.write(Data("snapshot: menu rendering failed\n".utf8))
            return 1
        }
        for tile in notchTiles {
            let url = directoryURL.appendingPathComponent("\(tile.name).png")
            guard let image = tile.image, write(image, to: url) else {
                FileHandle.standardError.write(Data("snapshot: notch dock rendering failed (\(tile.name))\n".utf8))
                return 1
            }
            print("snapshot: wrote \(url.path)")
        }
        print("snapshot: wrote \(sheetURL.path) and \(menuURL.path)")
        return 0
    }

    // MARK: Notch dock scenes

    /// A 14-inch MacBook Pro: 1512 x 982 pt with a 185 x 32 pt camera housing.
    private static let notchScreen = CGRect(x: 0, y: 0, width: 1512, height: 982)
    private static let notchCutout = HardwareCutout(width: 185, height: 32)
    private static var notchPanel: CGRect {
        NotchDockGeometry.panelFrame(screenFrame: notchScreen, cutout: notchCutout, menuBarHeight: 32)
    }
    private static var notchBody: CGRect {
        NotchDockGeometry.bodyRect(screenFrame: notchScreen, cutout: notchCutout, menuBarHeight: 32)
    }
    private static var notchBand: CGFloat {
        NotchDockGeometry.solidBandDepth(cutout: notchCutout, menuBarHeight: 32)
    }

    /// The top centre of the screen: menu bar, the hardware notch (dark grey so the weld shows), the docked
    /// panel; with `draggedMascot` the free panel hangs under the hint as during a drag.
    private static func notchScene(
        _ viewModel: OverlayViewModel,
        style: NotchEyesStyle,
        pointerTracker: MascotPointerTracker,
        draggedMascot: (some View)? = Optional<EmptyView>.none
    ) -> NSImage? {
        let panel = notchPanel
        let width: CGFloat = 560
        let height: CGFloat = draggedMascot == nil ? panel.height + 20 : panel.height + 250
        let scene = ZStack(alignment: .top) {
            desktopBackdrop
            Rectangle().fill(Color.black.opacity(0.35)).frame(height: 32)
            HStack {
                Text("Finder   File   Edit   View").font(.system(size: 13, weight: .medium)).foregroundStyle(.white.opacity(0.85))
                Spacer()
                Text("Sun 29 Nov 13:10").font(.system(size: 13, weight: .medium)).foregroundStyle(.white.opacity(0.85))
            }
            .padding(.horizontal, 10)
            .frame(height: 32)
            UnevenRoundedRectangle(bottomLeadingRadius: 9, bottomTrailingRadius: 9)
                .fill(Color(white: 0.16))
                .frame(width: notchCutout.width, height: notchCutout.height)
            NotchDockedView(viewModel: viewModel, style: style, panelSize: panel.size, pointerTracker: pointerTracker)
                .frame(width: panel.width, height: panel.height)
            if let draggedMascot {
                draggedMascot
                    .scaleEffect(0.75)
                    .offset(x: 40, y: panel.height - 60)
            }
        }
        .frame(width: width, height: height, alignment: .top)
        .clipped()
        return render(scene)
    }

    private static var desktopBackdrop: some View {
        LinearGradient(
            colors: [Color(red: 0.20, green: 0.24, blue: 0.33), Color(red: 0.10, green: 0.12, blue: 0.18)],
            startPoint: .topLeading,
            endPoint: .bottomTrailing
        )
    }

    private static func render<Content: View>(_ view: Content) -> NSImage? {
        let renderer = ImageRenderer(content: view.environment(\.colorScheme, .dark))
        renderer.scale = 2.0
        guard let cgImage = renderer.cgImage else { return nil }
        return NSImage(cgImage: cgImage, size: NSSize(width: cgImage.width / 2, height: cgImage.height / 2))
    }

    private static func write(_ image: NSImage, to url: URL) -> Bool {
        guard let tiff = image.tiffRepresentation,
              let bitmap = NSBitmapImageRep(data: tiff),
              let png = bitmap.representation(using: .png, properties: [:])
        else { return false }
        do {
            try png.write(to: url, options: .atomic)
            return true
        } catch {
            return false
        }
    }
}

// MARK: - Menu Sheet

/// The menu's own rows stacked like `NSMenu` stacks them, on a flat stand-in for the menu material.
@MainActor
private final class MenuSnapshotPanel: NSView {
    private var separatorLines: [CGFloat] = []

    override var isFlipped: Bool { true }

    convenience init(model: MenuBarPresentation, appearance: NSAppearance.Name) {
        self.init(frame: .zero)
        self.appearance = NSAppearance(named: appearance)
        autoresizesSubviews = false // rows keep the menu width when the panel takes its final frame

        let content = BipMenuContent()
        content.apply(model)

        var y = MenuMetrics.menuPadding
        for element in content.elements where !element.isHidden {
            if let view = element.view {
                view.frame = NSRect(x: 0.0, y: y, width: MenuMetrics.width, height: view.frame.height)
                addSubview(view)
                y += view.frame.height
            } else {
                separatorLines.append(y + MenuMetrics.separatorHeight / 2.0)
                y += MenuMetrics.separatorHeight
            }
        }
        frame = NSRect(x: 0.0, y: 0.0, width: MenuMetrics.width, height: y + MenuMetrics.menuPadding)
    }

    override func draw(_ dirtyRect: NSRect) {
        let isDark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        let shape = NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: 12.0, yRadius: 12.0)
        (isDark ? NSColor(white: 0.17, alpha: 1.0) : NSColor(white: 0.96, alpha: 1.0)).setFill()
        shape.fill()
        (isDark ? NSColor(white: 1.0, alpha: 0.16) : NSColor(white: 0.0, alpha: 0.14)).setStroke()
        shape.lineWidth = 1.0
        shape.stroke()

        NSColor.separatorColor.setFill()
        for y in separatorLines {
            NSRect(x: MenuMetrics.inset, y: y - 0.5, width: bounds.width - MenuMetrics.inset * 2.0, height: 1.0).fill()
        }
    }
}

@MainActor
private enum MenuSnapshotSheet {
    static func write(
        _ states: [(label: String, model: MenuBarPresentation, appearance: NSAppearance.Name)],
        to url: URL
    ) -> Bool {
        guard !states.isEmpty else { return false }
        let gap: CGFloat = 20.0
        let captionHeight: CGFloat = 26.0
        let columns = 2

        let panels = states.map { MenuSnapshotPanel(model: $0.model, appearance: $0.appearance) }
        let rowCount = (panels.count + columns - 1) / columns
        let rowHeights = (0..<rowCount).map { row in
            panels[(row * columns)..<min(panels.count, (row + 1) * columns)].map(\.frame.height).max() ?? 0.0
        }

        let sheet = FlippedView(frame: NSRect(
            x: 0.0,
            y: 0.0,
            width: gap + CGFloat(columns) * (MenuMetrics.width + gap),
            height: gap + rowHeights.reduce(0.0) { $0 + $1 + captionHeight + gap }
        ))

        var y = gap
        for row in 0..<rowCount {
            for column in 0..<columns {
                let index = row * columns + column
                guard index < panels.count else { break }
                let x = gap + CGFloat(column) * (MenuMetrics.width + gap)
                panels[index].setFrameOrigin(NSPoint(x: x, y: y))
                sheet.addSubview(panels[index])

                let caption = NSTextField(labelWithString: states[index].label)
                caption.font = .systemFont(ofSize: NSFont.smallSystemFontSize, weight: .medium)
                caption.textColor = NSColor(white: 0.55, alpha: 1.0)
                caption.frame = NSRect(x: x + 2.0, y: y + panels[index].frame.height + 6.0, width: MenuMetrics.width, height: 16.0)
                sheet.addSubview(caption)
            }
            y += rowHeights[row] + captionHeight + gap
        }

        sheet.layoutSubtreeIfNeeded()
        guard let bitmap = sheet.bitmapImageRepForCachingDisplay(in: sheet.bounds) else { return false }
        sheet.cacheDisplay(in: sheet.bounds, to: bitmap)
        guard let png = bitmap.representation(using: .png, properties: [:]) else { return false }
        do {
            try png.write(to: url, options: .atomic)
            return true
        } catch {
            return false
        }
    }

    private final class FlippedView: NSView {
        override var isFlipped: Bool { true }
    }
}
