import AppKit
import SwiftUI

/// Native menu items use explicitly sized images, without SwiftUI menu-view extraction.
struct ProviderPicker: NSViewRepresentable {
    @Binding var selection: AccountKind
    @Environment(\.layoutDirection) private var direction
    private let kinds: [AccountKind] = [.subscription, .codex, .gemini, .apiKey]

    func makeCoordinator() -> Coordinator { Coordinator(selection: $selection, kinds: kinds) }

    func makeNSView(context: Context) -> NSPopUpButton {
        let button = NSPopUpButton(frame: .zero, pullsDown: false)
        button.target = context.coordinator
        button.action = #selector(Coordinator.choose(_:))
        button.setContentHuggingPriority(.defaultLow, for: .horizontal)
        button.setAccessibilityLabel(L("ספק", "Provider"))
        for kind in kinds {
            button.addItem(withTitle: kind.label)
            button.lastItem?.image = ProviderLogo.menuImage(for: kind)
        }
        return button
    }

    func updateNSView(_ button: NSPopUpButton, context: Context) {
        context.coordinator.selection = $selection
        // Preserve menu items during SwiftUI updates so an open menu stays open.
        for (index, kind) in kinds.enumerated() {
            if button.item(at: index)?.title != kind.label {
                button.item(at: index)?.title = kind.label
            }
        }
        if let index = kinds.firstIndex(of: selection), button.indexOfSelectedItem != index {
            button.selectItem(at: index)
        }
        button.userInterfaceLayoutDirection = direction == .rightToLeft ? .rightToLeft : .leftToRight
        button.setAccessibilityLabel(L("ספק", "Provider"))
    }

    final class Coordinator: NSObject {
        var selection: Binding<AccountKind>
        let kinds: [AccountKind]
        init(selection: Binding<AccountKind>, kinds: [AccountKind]) {
            self.selection = selection
            self.kinds = kinds
        }
        @objc func choose(_ sender: NSPopUpButton) {
            guard kinds.indices.contains(sender.indexOfSelectedItem) else { return }
            selection.wrappedValue = kinds[sender.indexOfSelectedItem]
        }
    }
}
