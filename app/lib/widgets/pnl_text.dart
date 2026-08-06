import 'package:flutter/material.dart';

import '../theme/tokens.dart';

class PnlText extends StatelessWidget {
  const PnlText(
    this.value, {
    super.key,
    this.suffix = '',
    this.style,
    this.showSign = true,
  });

  final num value;
  final String suffix;
  final TextStyle? style;
  final bool showSign;

  @override
  Widget build(BuildContext context) {
    final sign = showSign && value > 0 ? '+' : '';
    final text = '$sign${value.toStringAsFixed(2)}$suffix';
    // Direction also encoded with prefix sign, not colour alone (NFR-030).
    // Sign prefix encodes direction without colour alone (NFR-030).
    return Semantics(
      label: value >= 0 ? 'Profit $text' : 'Loss $text',
      child: Text(
        text,
        style: tabular((style ?? const TextStyle(fontSize: 16, fontWeight: FontWeight.w600))
            .copyWith(color: pnlColor(value))),
      ),
    );
  }
}
