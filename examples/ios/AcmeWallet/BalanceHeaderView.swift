import SwiftUI

struct BalanceHeaderView: View {
    let balance: Decimal
    let transactionCount: Int

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("balance.title")
                .font(.headline)
                .foregroundStyle(.secondary)
            Text(balance, format: .currency(code: "EUR"))
                .font(.system(size: 34, weight: .bold))
            Text(String(format: String(localized: "transactions.count"), transactionCount))
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding()
    }
}
