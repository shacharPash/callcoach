import AppKit
import SwiftUI

/// Provider identity is separate from the account's active/connection status.
struct ProviderLogo: View {
    let kind: AccountKind
    var size: CGFloat = 24

    private var asset: String? {
        switch kind {
        case .subscription, .apiKey: return "claude"
        case .codex: return "openai"
        case .gemini: return "gemini"
        case .fake: return nil
        }
    }

    private var logo: NSImage? {
        guard let asset,
              let url = Bundle.main.url(forResource: asset, withExtension: "png", subdirectory: "ProviderLogos")
        else { return nil }
        return NSImage(contentsOf: url)
    }

    var body: some View {
        Group {
            if let logo {
                if kind == .gemini {
                    LinearGradient(colors: [Color(red: 0.25, green: 0.52, blue: 0.96),
                                            Color(red: 0.54, green: 0.45, blue: 0.88),
                                            Color(red: 0.85, green: 0.40, blue: 0.49)],
                                   startPoint: .bottomLeading, endPoint: .topTrailing)
                        .mask(Image(nsImage: logo).resizable().scaledToFit())
                } else {
                    Image(nsImage: logo).resizable().renderingMode(.template).scaledToFit()
                        .foregroundStyle(kind == .codex ? Color.primary : Color(red: 0.80, green: 0.47, blue: 0.36))
                }
            } else {
                Image(systemName: kind == .fake ? "play.rectangle" : "sparkles")
                    .resizable().scaledToFit().foregroundStyle(.secondary)
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}
