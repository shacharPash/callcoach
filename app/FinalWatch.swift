import Foundation
import SwiftUI

/// Which calls' final transcripts are being written now, read from the final passes' marks every few seconds, so the
/// call page and the home list can say "משפר את התמלול…" until it is done.
final class FinalWatch: ObservableObject {
    static let shared = FinalWatch()

    @Published private(set) var calls: Set<String> = []
    private var timer: Timer?
    private let read: () -> [String]

    init(read: @escaping () -> [String] = { Updater.runningFinals() }, every: TimeInterval = 3) {
        self.read = read
        guard every > 0 else { return }
        let timer = Timer(timeInterval: every, repeats: true) { [weak self] _ in self?.poll() }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
        poll()
    }

    deinit { timer?.invalidate() }

    func improving(_ folder: URL) -> Bool { calls.contains(folder.standardizedFileURL.path) }

    func poll() {
        let read = self.read
        DispatchQueue.global(qos: .utility).async {
            let now = Set(read())
            DispatchQueue.main.async { [weak self] in
                if self?.calls != now { self?.calls = now }
            }
        }
    }

    /// Sets the calls at once, for the checks.
    func set(_ now: [String]) { calls = Set(now) }

    static var pageText: String {
        L("משפר את התמלול… זה רץ ברקע אחרי השיחה ולוקח כמה דקות",
          "Improving the transcript… It runs in the background after the call and takes a few minutes")
    }
    static var rowText: String { L("משפר תמלול…", "Improving transcript…") }

    static func checks(_ root: URL) -> [String] {
        var p: [String] = []
        let watch = FinalWatch(read: { [] }, every: 0)
        watch.set(["/data/calls/2026-11-29_2025_general"])
        expect(watch.improving(URL(fileURLWithPath: "/data/calls/./2026-11-29_2025_general/")), "the call being improved", &p)
        expect(!watch.improving(URL(fileURLWithPath: "/data/calls/2026-11-25_1430_general")), "not another call", &p)
        expect(pageText.hasPrefix("משפר") || pageText.hasPrefix("Improving"), "the page says it", &p)
        return p
    }
}

/// A small spinner and what it is doing.
struct ImprovingLabel: View {
    let text: String
    var size: CGFloat = 12

    var body: some View {
        HStack(spacing: 6) {
            ProgressView().controlSize(.small).scaleEffect(size < 12 ? 0.7 : 0.85).frame(width: 14, height: 14)
            DirectedText(text, size: size).foregroundStyle(.secondary)
        }
    }
}
