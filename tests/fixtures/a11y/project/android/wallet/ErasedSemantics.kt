// A003: clearAndSetSemantics erasing an action. Each reported line ends with an "expect" comment
// naming the rule.
package com.example.wallet

@Composable
fun Cards(summary: String, checked: Boolean, onSubscribe: () -> Unit, onOpen: () -> Unit) {
    // The card is read as one sentence, and its button can no longer be activated.
    Card(
        modifier = Modifier.clearAndSetSemantics { contentDescription = summary }, // expect: A003
    ) {
        Text(summary)
        Button(onClick = onSubscribe) { Text("Subscribe") }
    }
    IconButton(
        onClick = onOpen,
        modifier = Modifier.clearAndSetSemantics { contentDescription = "Open" }, // expect: A003
    ) {
        Icon(Icons.Default.OpenInNew, contentDescription = null)
    }
    Row(
        Modifier
            .clearAndSetSemantics { stateDescription = summary } // expect: A003
            .toggleable(value = checked, onValueChange = { onOpen() }),
    ) {
        Text(summary)
    }
    Box(Modifier.clearAndSetSemantics { contentDescription = summary }) { // expect: A003
        Avatar(onClick = onOpen)
    }

    // Decorative: nothing to activate.
    Box(Modifier.clearAndSetSemantics { contentDescription = "Sales chart" }) { Chart(data) }
    // The node keeps its own click, declared before the clear.
    Row(Modifier.clickable(onClick = onOpen).clearAndSetSemantics { contentDescription = summary }) {
        Text(summary)
        Switch(checked = checked, onCheckedChange = null)
    }
    // The action is declared again in the block.
    Card(
        Modifier.clearAndSetSemantics {
            contentDescription = summary
            onClick(label = "Subscribe") { onSubscribe(); true }
        },
    ) {
        Button(onClick = onSubscribe) { Text("Subscribe") }
    }
    // Hidden on purpose: the row around it offers the same action.
    IconButton(onClick = onOpen, modifier = Modifier.clearAndSetSemantics {}) { Icon(icon, null) }
    IconButton(onClick = onOpen, modifier = Modifier.clearAndSetSemantics { hideFromAccessibility() }) {
        Icon(icon, null)
    }
    // A toggle that its parent operates, and a button without an action.
    Row(Modifier.clearAndSetSemantics { contentDescription = summary }) {
        Checkbox(checked = checked, onCheckedChange = null)
        IconButton(onClick = {}) { Icon(icon, null) }
    }
    val code = "Modifier.clearAndSetSemantics { }.clickable { }"
}
