// A004: a font size that ignores Dynamic Type. Each reported line ends with an "expect" comment
// naming the rule.
import SwiftUI

struct Fonts: View {
    @ScaledMetric(relativeTo: .body) private var symbolSize: CGFloat = 17
    private let titleSize: CGFloat = 28

    var body: some View {
        VStack {
            Text("Balance").font(.system(size: 13)) // expect: A004
            Text("Title").font(.system(size: titleSize, weight: .bold)) // expect: A004
            Text("Caption")
                .padding()
                .font(Font.system(size: 11)) // expect: A004
            Text("Brand").font(.custom("Avenir", fixedSize: 15)) // expect: A004
            Text(title).font(.system(size: 12)).frame(height: 20) // expect: A004

            // Text styles, fonts relative to one, scaled sizes: not reported.
            Text("Body").font(.body)
            Text("Body").font(.system(.body, design: .rounded))
            Text("Brand").font(.custom("Avenir", size: 15))
            Text("Brand").font(.custom("Avenir", size: 15, relativeTo: .headline))
            Text("Scaled").font(.system(size: symbolSize))
            Text("Scaled").font(.system(size: UIFontMetrics.default.scaledValue(for: 15)))
            GeometryReader { proxy in
                Text("Initials").font(.system(size: proxy.size.width / 2))
            }
            // Pictures sized in points: they truncate no text.
            Image(systemName: "star.fill").font(.system(size: 24))
            Image(systemName: "bell").foregroundStyle(.red).font(.system(size: 24))
            Text("🎉").font(.system(size: 60))
            Button { close() } label: { Image(systemName: "xmark") }.font(.system(size: 20))
            Text(".font(.system(size: 13))")
        }
    }
}

let captionFont = Font.system(size: 12) // expect: A004

#Preview {
    Text("Preview").font(.system(size: 40))
}

struct Fonts_Previews: PreviewProvider {
    static var previews: some View {
        Text("Preview").font(.system(size: 40))
    }
}
