// A001: a number cut to one line by TextOverflow.Clip. Each reported line ends with an
// "expect" comment naming the rule.
package com.example.wallet

import androidx.compose.foundation.text.BasicText
import androidx.compose.material3.Text
import androidx.compose.ui.text.style.TextOverflow
import java.text.NumberFormat

@Composable
fun Balances(account: Account, amount: Double, count: Int, unread: Int, userName: String) {
    Text(String.format("%,.2f", amount), maxLines = 1) // expect: A001
    Text(text = "%d items".format(count), maxLines=1) // expect: A001
    Text( // expect: A001
        text = NumberFormat.getCurrencyInstance().format(amount),
        softWrap = false,
    )
    Text(formatPrice(amount), maxLines = 1, overflow = TextOverflow.Clip) // expect: A001
    Text(account.formattedBalance, maxLines = 2, overflow = TextOverflow.Clip) // expect: A001
    BasicText(text = balanceLabel(account), maxLines = 1) // expect: A001
    // autoSize shrinks the text down to its smallest size, then clips it like any other.
    Text(formatPrice(amount), maxLines = 1, autoSize = TextAutoSize.StepBased()) // expect: A001

    // Not a number, not clipped, or cut visibly: not reported.
    Text(userName, maxLines = 1)
    Text("%d items", maxLines = 1)
    Text("%s".format(userName), maxLines = 1)
    Text("Save 50%daily".format(userName), maxLines = 1)
    Text(formatPrice(amount), maxLines = 1, overflow = TextOverflow.Ellipsis)
    Text(
        formatPrice(amount),
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
        autoSize = TextAutoSize.StepBased(),
    )
    Text(formatPrice(amount), autoSize = TextAutoSize.StepBased())
    Text(formatPrice(amount))
    Text(formatPrice(amount), maxLines = 2)
    Text(formatPrice(amount), maxLines = Int.MAX_VALUE, overflow = TextOverflow.Clip)
    Text(formatPrice(amount), maxLines = 1, overflow = overflow)
    Text(text = "formatPrice(amount)", maxLines = 1)
    // Text(formatPrice(amount), maxLines = 1)
    /* Text(formatPrice(amount), maxLines = 1) */
    Text(
        text = userName,
        modifier = Modifier.semantics { contentDescription = formatPrice(amount) },
        maxLines = 1,
    )

    // Suspended with a reason, on the line or alone above it.
    Text("%d".format(unread), maxLines = 1) // i18n-gates: ignore A001 -- capped at 99 upstream
    // i18n-gates: ignore A001 -- capped at 99 upstream
    Text("%d".format(unread), maxLines = 1)
    // Without a reason, a suppression suspends nothing.
    // i18n-gates: ignore A001
    Text("%d".format(unread), maxLines = 1) // expect: A001
}

@Composable
fun Text(value: String, maxLines: Int = 1) = BasicText(value, maxLines = maxLines)

@Preview
@Composable
private fun BalancesPreview() {
    Text("%d".format(42), maxLines = 1)
}
