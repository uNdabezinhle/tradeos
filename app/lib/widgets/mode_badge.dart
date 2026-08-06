import 'package:flutter/material.dart';

import '../theme/tokens.dart';

class ModeBadge extends StatelessWidget {
  const ModeBadge(this.mode, {super.key, this.compact = false});

  final String mode;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final label = modeLabel(mode);
    final color = modeColor(mode);
    return Semantics(
      label: 'Execution mode $label',
      child: Container(
        padding: EdgeInsets.symmetric(horizontal: compact ? 6 : 10, vertical: compact ? 2 : 4),
        decoration: BoxDecoration(
          color: color.withOpacity(0.15),
          borderRadius: BorderRadius.circular(6),
          border: Border.all(color: color.withOpacity(0.5)),
        ),
        child: Text(
          label,
          style: TextStyle(
            color: color,
            fontSize: compact ? 10 : 12,
            fontWeight: FontWeight.w700,
            letterSpacing: 0.6,
          ),
        ),
      ),
    );
  }
}
