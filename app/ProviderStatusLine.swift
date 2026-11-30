import SwiftUI

/// Only faults occupy permanent space; routine connection details are opened on demand.
struct ProviderStatusLine: View {
    @ObservedObject var state: AppState
    @Environment(\.panelScale) private var scale

    static func message(agent: String, busy: Bool, responded: Bool) -> String {
        if agent == "auth" { return L("נדרשת התחברות בהגדרות החשבונות", "Sign in in account settings") }
        if agent == "unavailable" { return L("אין מענה מהספק, מנסה שוב", "Provider unavailable, retrying") }
        if agent == "off" { return L("אין חשבון AI פעיל", "No active AI account") }
        if busy { return L("ממתין לתשובת AI…", "Waiting for AI response…") }
        return responded ? L("התקבלה תשובת AI", "AI response received")
                         : L("טרם התקבלה תשובה בשיחה", "No response received in this call yet")
    }

    var body: some View {
        Label(Self.message(agent: state.model.agent, busy: false, responded: false),
              systemImage: "exclamationmark.triangle.fill")
            .font(.system(size: 11 * scale)).foregroundStyle(.orange)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct UsageConnectionButton: View {
    @ObservedObject var state: AppState
    var compact = false
    @ViewState private var open = false
    @Environment(\.panelScale) private var scale

    var body: some View {
        Button { open.toggle() } label: {
            if compact {
                if let account = state.accounts.active { ProviderLogo(kind: account.kind, size: 14 * scale) }
                else { Image(systemName: "sparkles") }
            } else {
                Label(L("שימוש וחיבור", "Usage and connection"), systemImage: "chart.bar")
                    .font(.system(size: 11 * scale)).foregroundStyle(.secondary)
            }
        }
        .buttonStyle(PressDim())
        .accessibilityLabel(L("שימוש וחיבור", "Usage and connection"))
        .help(L("פרטי ספק, חשבון ושימוש", "Provider, account and usage details"))
        .popover(isPresented: $open) {
            UsageConnectionView(state: state, close: { open = false })
                .environment(\.panelScale, 1)
                .background(CaptureExcluded())
        }
    }
}

struct UsageConnectionView: View {
    @ObservedObject var state: AppState
    var close: () -> Void

    var body: some View {
        let m = state.model
        let account = state.accounts.active
        let knownTokens = account?.kind != .codex && account?.kind != .gemini
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(L("שימוש וחיבור", "Usage and connection")).font(.system(size: 15, weight: .semibold))
                Spacer()
                Button(action: close) { Image(systemName: "xmark") }.buttonStyle(.plain)
                    .accessibilityLabel(L("סגור", "Close"))
            }
            row(L("ספק", "Provider"), account?.kind.label ?? L("לא נבחר", "None selected"))
            row(L("חשבון", "Account"), account?.shown ?? L("לא נבחר", "None selected"))
            row(L("מצב", "Status"), ProviderStatusLine.message(agent: m.agent,
                busy: m.status?.agentBusy == true, responded: m.status?.agentResponded == true))
            if let requests = m.status?.requests ?? m.usage?.call.requests {
                row(L("בקשות שהושלמו בשיחה", "Completed requests in this call"), String(requests))
            }
            row(L("טוקנים בשיחה", "Tokens in this call"), knownTokens
                ? m.status?.tokens.map(Usage.tokens) ?? L("טרם דווחו", "Not reported yet")
                : L("לא דווחו", "Not reported"))
            if !knownTokens {
                Text(L("החיבור אינו מחזיר ספירת טוקנים. זו לא צריכה של אפס: הבקשות עדיין משתמשות במנוי.",
                       "This connection does not report token counts. Usage is not zero: requests still use your subscription."))
                    .foregroundStyle(.secondary)
            }
            DisclosureGroup(L("אבחון ופרטי שימוש", "Diagnostics and usage details")) {
                VStack(alignment: .leading, spacing: 8) {
                    if let models = m.status?.aiModels {
                        ForEach(models.keys.sorted(), id: \.self) { feature in
                            Text(L("מודל אחרון (\(ResponseModesView.label(feature))): \(models[feature] ?? "")",
                                   "Last model (\(feature)): \(models[feature] ?? "")"))
                        }
                    }
                    if let setup = m.status?.aiSetupSeconds, let response = m.status?.aiResponseSeconds {
                        Text(L("בקשה אחרונה: הקמה \(String(format: "%.2f", setup)) שנ׳, תשובה \(String(format: "%.1f", response)) שנ׳",
                               "Last request: setup \(String(format: "%.2f", setup))s, response \(String(format: "%.1f", response))s"))
                    }
                    UsageWindow(status: m.status, tokensAvailable: knownTokens, chips: m.chips, close: close)
                }.padding(.top, 8)
            }
        }
        .font(.system(size: 12))
        .padding(16).frame(width: 360)
        .fixedSize(horizontal: false, vertical: true)
    }

    private func row(_ title: String, _ value: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text(title).foregroundStyle(.secondary)
            Spacer(minLength: 8)
            Text(value).multilineTextAlignment(.trailing)
        }
    }
}

struct ResponseSettingsButton: View {
    @ViewState private var open = false
    @Environment(\.panelScale) private var scale

    var body: some View {
        Button { open.toggle() } label: {
            Label(L("הגדרות המאמן", "Coach settings"), systemImage: "slider.horizontal.3")
                .font(.system(size: 11 * scale)).foregroundStyle(.secondary)
        }
        .buttonStyle(PressDim())
        .popover(isPresented: $open) {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Text(L("הגדרות המאמן", "Coach settings")).font(.system(size: 15, weight: .semibold))
                    Spacer()
                    Button { open = false } label: { Image(systemName: "xmark") }
                        .buttonStyle(.plain).accessibilityLabel(L("סגור", "Close"))
                }
                ResponseModesView(status: nil)
            }
            .environment(\.panelScale, 1)
            .padding(16).frame(width: 360)
            .background(CaptureExcluded())
        }
    }
}
