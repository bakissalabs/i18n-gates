// A002: text in a fixed height. Each reported line ends with an "expect" comment naming the rule.
import SwiftUI

struct Rows: View {
    @ScaledMetric private var rowHeight: CGFloat = 44
    private let badgeHeight: CGFloat = 20
    @State private var name = ""
    let title: String

    var body: some View {
        VStack {
            Text(title)
                .font(.headline)
                .padding(.horizontal)
                .frame(height: 44) // expect: A002
            Label("Inbox", systemImage: "tray").frame(height: badgeHeight) // expect: A002
            TextField("Name", text: $name)
                .frame(height: 36) // expect: A002
            Button("Continue") { submit() }
                .frame(maxWidth: .infinity)
                .frame(height: 50) // expect: A002
            HStack {
                Image(systemName: "star")
                Text(title)
            }
            .frame(height: 32) // expect: A002
            Button {
                submit()
            } label: {
                Text("Send")
            }
            .frame(height: 40) // expect: A002

            // A minimum, a scaled or measured height, text that cannot be cut: not reported.
            Text(title).frame(minHeight: 44)
            Text(title).frame(height: rowHeight)
            GeometryReader { proxy in
                Text(title).frame(height: proxy.size.height)
            }
            Text(title).fixedSize(horizontal: false, vertical: true).frame(height: 44)
            Text(title).lineLimit(1).minimumScaleFactor(0.5).frame(height: 20)
            Text("Placeholder").hidden().frame(height: 300)
            Text("•").frame(width: 8, height: 8)
            Label("Edit", systemImage: "pencil").frame(width: 25, height: 25)
            // A banner, a picture, an icon button, a frame that is not on the text.
            ZStack {
                Image("hero")
                Text(title)
            }
            .frame(height: 300)
            Rectangle().frame(height: 1)
            Image(systemName: "star").frame(height: 24)
            Button { submit() } label: { Image(systemName: "xmark") }.frame(height: 44)
            Text(title).background(Rectangle().frame(height: 2), alignment: .bottom)
            Text("Text(title).frame(height: 44)")
            // Text(title).frame(height: 44)
        }
    }
}
