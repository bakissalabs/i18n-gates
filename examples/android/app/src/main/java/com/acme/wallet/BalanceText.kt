package com.acme.wallet

import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.text.style.TextOverflow
import com.acme.wallet.format.formatMoney

@Composable
fun BalanceText(balance: Long) {
    Text(
        text = formatMoney(balance),
        maxLines = 1,
        overflow = TextOverflow.Clip,
    )
}
