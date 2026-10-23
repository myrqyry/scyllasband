import SwiftUI
import ScyllasBandKit

struct SegmentSettingsView: View {
    @Binding var settings: SegmentSettings
    let bundleInfo: SBScyllasBandBundleInfo
    @Environment(\.dismiss) private var dismiss

    private var selectedVoice: SBScyllasBandVoice {
        bundleInfo.voice(withIdentifier: settings.voiceIdentifier) ?? bundleInfo.voices[0]
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("Speaker") {
                    Picker("Voice", selection: $settings.voiceIdentifier) {
                        ForEach(bundleInfo.voices, id: \.identifier) { voice in
                            Text(voice.friendlyName).tag(voice.identifier)
                        }
                    }
                    .onChange(of: settings.voiceIdentifier) {
                        if !selectedVoice.languages.contains(settings.language) {
                            settings.language = selectedVoice.defaultLanguage
                        }
                    }

                    Picker("Language", selection: $settings.language) {
                        ForEach(selectedVoice.languages, id: \.self) { language in
                            Text(languageLabel(language)).tag(language)
                        }
                    }
                }

                Section("Presets") {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 92), spacing: 8)], spacing: 8) {
                        ForEach(DeliveryPreset.allCases) { preset in
                            presetButton(preset)
                        }
                    }
                    .padding(.vertical, 4)
                }

                Section {
                    Toggle("Experimental: expand delivery to 0–4", isOn: $settings.delivery.expandRange)
                        .onChange(of: settings.delivery.expandRange) {
                            settings.delivery.normalize()
                        }
                    ForEach(DeliveryAxis.allCases) { axis in
                        DeliverySlider(axis: axis, value: $settings.delivery[dynamicMember: axis.keyPath],
                                       expanded: settings.delivery.expandRange)
                    }
                } header: {
                    Text("Delivery")
                } footer: {
                    Text("2 is neutral. Expanded values are experimental and can sound unstable. The usual slider limits are safer; listen before assuming extremes sound better.")
                }
                Section("Synthesis") {
                    Picker("Compute preset", selection: $settings.quality) {
                        ForEach(QualityPreset.allCases) { quality in
                            Text(quality.title).tag(quality)
                        }
                    }
                    Text("Higher budgets evaluate the model more often, but may not improve perceived speech quality.")
                        .font(.caption)
                }
            }
            .navigationTitle("Speaker settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") {
                        settings.validate(using: bundleInfo)
                        dismiss()
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func presetButton(_ preset: DeliveryPreset) -> some View {
        let button = Button {
            var updated = preset.delivery
            updated.expandRange = settings.delivery.expandRange
            settings.delivery = updated
        } label: {
            Text(preset.title)
                .frame(maxWidth: .infinity)
        }
        .accessibilityHint("Applies the \(preset.title.lowercased()) delivery")
        if settings.delivery == preset.delivery {
            button.buttonStyle(.borderedProminent)
                .accessibilityAddTraits(.isSelected)
        } else {
            button.buttonStyle(.bordered)
        }
    }
}

private struct DeliverySlider: View {
    let axis: DeliveryAxis
    @Binding var value: Float
    let expanded: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(axis.title)
                Spacer()
                Text(value, format: .number.precision(.fractionLength(1)))
                    .monospacedDigit()
                    .foregroundStyle(value == DeliverySettings.neutralValue ? Color(uiColor: .secondaryLabel) : .accentColor)
            }
            Slider(value: $value, in: axis.activeRange(expanded: expanded), step: 0.1) {
                Text(axis.title)
            }
            HStack {
                Text(axis.range.low)
                Spacer()
                Text(axis.range.high)
            }
            .font(.caption2)
            .foregroundStyle(Color(uiColor: .secondaryLabel))
            .accessibilityHidden(true)
        }
        .accessibilityElement(children: .contain)
        .accessibilityHint("Lower: \(axis.range.low). Higher: \(axis.range.high).")
    }
}
