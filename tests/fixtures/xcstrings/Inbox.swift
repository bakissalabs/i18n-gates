import SwiftUI

struct InboxView: View {
    let unread: Int
    let threads: Int
    let senders: Int
    let user: String
    var body: some View {
        VStack {
            Text("Inbox")
            Text("Archive")
            Text("Welcome back, \(user)")
            Text("\(unread) unread messages")
            Text("\(threads) threads from \(senders) senders")
            Text("Swipe to delete")
        }
    }
}
