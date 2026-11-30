import SwiftUI

final class ResponsePreferences: ObservableObject {
    static let defaults = ["questions": "fast", "terms": "fast", "translation": "fast",
                           "summary": "smart", "preparation": "smart", "details": "fast"]
    @Published var values: [String: String]
    @Published var problem: String?
    private let file: URL

    init(file: URL = Paths.tools.appendingPathComponent("response-modes.json")) {
        self.file = file
        let saved = (try? Data(contentsOf: file)).flatMap { try? JSONDecoder().decode([String: String].self, from: $0) } ?? [:]
        values = Self.defaults.merging(saved.filter { Self.defaults[$0.key] != nil && ["fast", "smart"].contains($0.value) }) { _, new in new }
    }

    func set(_ feature: String, _ mode: String) {
        guard Self.defaults[feature] != nil, ["fast", "smart"].contains(mode) else { return }
        var next = values
        next[feature] = mode
        do {
            try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
            try JSONEncoder().encode(next).write(to: file, options: .atomic)
            values = next
            problem = nil
        } catch {
            problem = L("לא הצלחתי לשמור את הבחירה", "Could not save this choice")
        }
    }
}

struct ResponseModesView: View {
    @StateObject private var preferences = ResponsePreferences()
    let status: Status?
    @Environment(\.panelScale) private var scale

    var body: some View {
        VStack(alignment: .leading, spacing: 8 * scale) {
            Text(L("סגנון התשובות", "Response style")).fontWeight(.medium)
            VStack(alignment: .leading, spacing: 6 * scale) {
                row("questions", L("שאלות והצעות", "Questions and suggestions"))
                row("terms", L("מושגים", "Terms"))
                row("translation", L("תרגום חי", "Live translation"))
                row("details", L("הרחבה וצילום", "Details and screenshots"))
                row("summary", L("סיכומים", "Summaries"))
                row("preparation", L("תדריכים", "Briefs"))
                Text(L("השינוי חל מהבקשה הבאה. במצב חכם שאלות אוטומטיות יכולות להגיע עד 45 שניות אחרי ההקשר. היכולות תלויות בחשבון.", "Applies to the next request. Smart automatic questions may arrive up to 45 seconds after their context. Capabilities depend on your account."))
                    .foregroundStyle(.secondary)
                if let problem = preferences.problem { Text(problem).foregroundStyle(.red) }
            }.padding(.top, 6 * scale)
        }.font(.system(size: 11 * scale))
    }

    private func row(_ feature: String, _ title: String) -> some View {
        HStack {
            Text(title).frame(maxWidth: .infinity, alignment: .leading)
            Picker(title, selection: Binding(get: { preferences.values[feature] ?? "fast" },
                                            set: { preferences.set(feature, $0) })) {
                Text(L("מהיר", "Fast")).tag("fast")
                Text(L("חכם", "Smart")).tag("smart")
            }.pickerStyle(.segmented).labelsHidden().frame(width: 135 * scale)
        }
    }

    static func label(_ feature: String) -> String {
        ["questions": "שאלות", "terms": "מושגים", "translation": "תרגום", "details": "הרחבה",
         "summary": "סיכום", "preparation": "תדריך"][feature] ?? feature
    }
}
