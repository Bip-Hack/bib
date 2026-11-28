import CoreGraphics
import Foundation
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers

/// Single-window ScreenCaptureKit capture used strictly for approved `escalate` turns.
/// Never captures the full desktop; downscales to `<= 1280px` PNG.
public enum WindowCapture {
    public static let maxDimensionDefault = 1280

    /// Computes aspect-preserving scaled pixel dimensions capped at `maxDimension`.
    public static func scaledDimensions(
        width: Int,
        height: Int,
        maxDimension: Int = maxDimensionDefault
    ) -> (width: Int, height: Int) {
        guard width > 0, height > 0 else { return (1, 1) }
        let cap = max(64, min(maxDimension, maxDimensionDefault))
        let longest = max(width, height)
        guard longest > cap else {
            return (width, height)
        }
        let scale = Double(cap) / Double(longest)
        let scaledW = max(1, Int((Double(width) * scale).rounded()))
        let scaledH = max(1, Int((Double(height) * scale).rounded()))
        return (scaledW, scaledH)
    }

    /// Captures ONLY the target window ID via `SCContentFilter(desktopIndependentWindow:)`.
    public static func captureWindow(
        windowId: UInt32,
        maxDimension: Int = maxDimensionDefault,
        includeBase64: Bool = true,
        outputPath: String? = nil
    ) async -> WindowCaptureResult {
        let start = CFAbsoluteTimeGetCurrent()

        guard windowId != 0 else {
            return WindowCaptureResult(
                ok: false,
                windowId: 0,
                appName: "",
                windowTitle: "",
                width: 0,
                height: 0,
                pngBase64: nil,
                path: nil,
                ms: elapsedMs(since: start),
                error: "window_id_required_never_full_desktop"
            )
        }

        guard CGPreflightScreenCaptureAccess() else {
            return WindowCaptureResult(
                ok: false,
                windowId: windowId,
                appName: "",
                windowTitle: "",
                width: 0,
                height: 0,
                pngBase64: nil,
                path: nil,
                ms: elapsedMs(since: start),
                error: "screen_recording_permission_missing"
            )
        }

        do {
            let shareable = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
            guard let targetWindow = shareable.windows.first(where: { $0.windowID == CGWindowID(windowId) }) else {
                return WindowCaptureResult(
                    ok: false,
                    windowId: windowId,
                    appName: "",
                    windowTitle: "",
                    width: 0,
                    height: 0,
                    pngBase64: nil,
                    path: nil,
                    ms: elapsedMs(since: start),
                    error: "window_not_found"
                )
            }

            let filter = SCContentFilter(desktopIndependentWindow: targetWindow)
            let dims = scaledDimensions(
                width: Int(targetWindow.frame.width.rounded()),
                height: Int(targetWindow.frame.height.rounded()),
                maxDimension: maxDimension
            )

            let config = SCStreamConfiguration()
            config.width = dims.width
            config.height = dims.height
            config.showsCursor = false
            config.capturesAudio = false
            config.scalesToFit = true

            if #available(macOS 26.0, *) {
                config.captureResolution = .nominal
            }

            let image = try await SCScreenshotManager.captureImage(
                contentFilter: filter,
                configuration: config
            )

            guard let pngData = encodePNG(image) else {
                return WindowCaptureResult(
                    ok: false,
                    windowId: windowId,
                    appName: targetWindow.owningApplication?.applicationName ?? "",
                    windowTitle: targetWindow.title ?? "",
                    width: image.width,
                    height: image.height,
                    pngBase64: nil,
                    path: nil,
                    ms: elapsedMs(since: start),
                    error: "png_encoding_failed"
                )
            }

            var savedPath: String? = nil
            if let explicitPath = outputPath, let safeURL = PathValidator.validateHomePath(explicitPath) {
                try FileManager.default.createDirectory(
                    at: safeURL.deletingLastPathComponent(),
                    withIntermediateDirectories: true,
                    attributes: [.posixPermissions: 0o700]
                )
                try pngData.write(to: safeURL, options: .atomic)
                savedPath = safeURL.path
            }

            return WindowCaptureResult(
                ok: true,
                windowId: windowId,
                appName: targetWindow.owningApplication?.applicationName ?? "",
                windowTitle: targetWindow.title ?? "",
                width: image.width,
                height: image.height,
                pngBase64: includeBase64 ? pngData.base64EncodedString() : nil,
                path: savedPath,
                ms: elapsedMs(since: start)
            )
        } catch {
            return WindowCaptureResult(
                ok: false,
                windowId: windowId,
                appName: "",
                windowTitle: "",
                width: 0,
                height: 0,
                pngBase64: nil,
                path: nil,
                ms: elapsedMs(since: start),
                error: error.localizedDescription
            )
        }
    }

    public static func encodePNG(_ image: CGImage) -> Data? {
        let data = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(data, UTType.png.identifier as CFString, 1, nil) else {
            return nil
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else {
            return nil
        }
        return data as Data
    }

    private static func elapsedMs(since start: CFAbsoluteTime) -> Double {
        ((CFAbsoluteTimeGetCurrent() - start) * 1000.0).rounded(toPlaces: 2)
    }
}
