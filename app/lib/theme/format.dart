// Number formatting for anything shown as a price or an amount of money.
//
// Decimal places come from Settings → Trading preferences (2, 4, 6 or 8;
// default 4) and are set app-wide in [NumberDisplay.decimals]. A price under 1
// (PEPE, DOGE, ADA) always keeps at least 4 significant digits so it never
// shows as 0.0000. Quantities, unit counts and percentages are not formatted here.

import 'dart:math';

class NumberDisplay {
  /// Decimal places for prices and amounts. Updated from the user's preferences.
  static int decimals = 4;
}

double? toDouble(dynamic v) {
  if (v == null) return null;
  if (v is num) return v.toDouble();
  return double.tryParse('$v'.trim());
}

/// Money / balances / P&L / fees, at the chosen decimals. Non-numbers pass through.
String fmtAmount(dynamic v, {String empty = '—', int? decimals}) {
  if (v == null || '$v'.isEmpty) return empty;
  final d = toDouble(v);
  return d == null ? '$v' : d.toStringAsFixed(decimals ?? NumberDisplay.decimals);
}

/// Market prices at the chosen decimals; prices under 1 keep 4 significant digits.
String fmtPrice(dynamic v, {String empty = '—', int? decimals}) {
  if (v == null || '$v'.isEmpty) return empty;
  final d = toDouble(v);
  if (d == null) return '$v';
  final places = decimals ?? NumberDisplay.decimals;
  if (d != 0 && d.abs() < 1) {
    final significant = (3 - (log(d.abs()) / ln10).floor()).clamp(places, 12);
    var s = d.toStringAsFixed(significant);
    // Trim zeros beyond the chosen decimals
    while (s.contains('.') && s.split('.')[1].length > places && s.endsWith('0')) {
      s = s.substring(0, s.length - 1);
    }
    return s;
  }
  return d.toStringAsFixed(places);
}
