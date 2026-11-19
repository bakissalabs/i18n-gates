// A002: text in a fixed height. Each reported line ends with an "expect" comment naming the rule.
package com.example.wallet

@Composable
fun Rows(title: String, initials: String, loading: Boolean, rowHeight: Dp) {
    Text(title, Modifier.height(24.dp)) // expect: A002
    Text(
        text = title,
        modifier = Modifier
            .padding(8.dp)
            .requiredHeight(40.dp), // expect: A002
    )
    Text(text = "3", modifier = Modifier.size(16.dp)) // expect: A002
    Text(title, modifier = Modifier.size(width = 120.dp, height = 32.dp)) // expect: A002
    Row(
        modifier = Modifier.fillMaxWidth().height(56.dp), // expect: A002
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Default.Star, contentDescription = null)
        Text(title)
    }
    Button(onClick = onContinue, modifier = Modifier.height(36.dp)) { // expect: A002
        if (loading) {
            CircularProgressIndicator()
        } else {
            Text("Continue")
        }
    }

    // A minimum, a height derived from the text or held in a variable: not reported.
    Text(title, Modifier.heightIn(min = 48.dp))
    Text(title, Modifier.defaultMinSize(minHeight = 48.dp))
    Text(title, Modifier.height(IntrinsicSize.Min))
    Text(title, Modifier.height(with(LocalDensity.current) { 24.sp.toDp() }))
    Text(title, Modifier.height(rowHeight))
    Text(title, Modifier.width(120.dp))
    Text("★", Modifier.size(24.dp))
    // Fixed heights that cut no text: an avatar, a banner, a grandchild, no text at all.
    Box(Modifier.size(40.dp).clip(CircleShape)) { Text(initials) }
    Box(Modifier.height(200.dp)) {
        Image(painter = banner, contentDescription = null)
        Text(title)
    }
    Column(Modifier.height(56.dp)) { Card { Text(title) } }
    Row(Modifier.height(48.dp)) { Icon(Icons.Default.Star, contentDescription = null) }
    Spacer(Modifier.height(16.dp))
    HorizontalDivider(Modifier.height(1.dp))
    val label = "Text(title, Modifier.height(24.dp))"
    // Text(title, Modifier.height(24.dp))
}
