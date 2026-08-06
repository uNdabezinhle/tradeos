import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';

/// Design tokens — colourblind-safe P&L (teal/coral, not red/green) NFR-030.
class TradeosColors {
  static const bg = Color(0xFF0B0F14);
  static const surface = Color(0xFF141A22);
  static const surfaceAlt = Color(0xFF1C2430);
  static const border = Color(0xFF2A3544);
  static const text = Color(0xFFE8EEF5);
  static const textMuted = Color(0xFF8B9BB0);
  static const accent = Color(0xFF5B8DEF);
  static const profit = Color(0xFF2DD4BF); // teal
  static const loss = Color(0xFFF97066); // coral
  static const warning = Color(0xFFF5A524);
  static const shadowMode = Color(0xFF8B9BB0);
  static const liveMode = Color(0xFFF97066);
  static const simulatedMode = Color(0xFFA78BFA);
}

class TradeosTheme {
  static ThemeData dark({bool reduceMotion = false}) {
    final base = ThemeData(
      useMaterial3: true,
      brightness: Brightness.dark,
      scaffoldBackgroundColor: TradeosColors.bg,
      colorScheme: const ColorScheme.dark(
        primary: TradeosColors.accent,
        surface: TradeosColors.surface,
        error: TradeosColors.loss,
      ),
    );
    return base.copyWith(
      pageTransitionsTheme: reduceMotion
          ? const PageTransitionsTheme(
              builders: {
                TargetPlatform.android: FadeUpwardsPageTransitionsBuilder(),
                TargetPlatform.iOS: FadeUpwardsPageTransitionsBuilder(),
                TargetPlatform.windows: FadeUpwardsPageTransitionsBuilder(),
                TargetPlatform.macOS: FadeUpwardsPageTransitionsBuilder(),
                TargetPlatform.linux: FadeUpwardsPageTransitionsBuilder(),
              },
            )
          : base.pageTransitionsTheme,
      textTheme: GoogleFonts.interTextTheme(base.textTheme).apply(
        bodyColor: TradeosColors.text,
        displayColor: TradeosColors.text,
      ),
      appBarTheme: const AppBarTheme(
        backgroundColor: TradeosColors.bg,
        elevation: 0,
        centerTitle: false,
      ),
      cardTheme: CardTheme(
        color: TradeosColors.surface,
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(12),
          side: const BorderSide(color: TradeosColors.border),
        ),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: TradeosColors.surfaceAlt,
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(10),
          borderSide: const BorderSide(color: TradeosColors.border),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(10),
          borderSide: const BorderSide(color: TradeosColors.border),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(10),
          borderSide: const BorderSide(color: TradeosColors.accent),
        ),
        labelStyle: const TextStyle(color: TradeosColors.textMuted),
      ),
      elevatedButtonTheme: ElevatedButtonThemeData(
        style: ElevatedButton.styleFrom(
          backgroundColor: TradeosColors.accent,
          foregroundColor: Colors.white,
          minimumSize: const Size.fromHeight(48),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: TradeosColors.text,
          side: const BorderSide(color: TradeosColors.border),
          minimumSize: const Size.fromHeight(48),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        ),
      ),
    );
  }
}

/// Tabular figures for aligned numeric columns (NFR-031).
TextStyle tabular(TextStyle? base) =>
    (base ?? const TextStyle()).copyWith(fontFeatures: const [FontFeature.tabularFigures()]);

Color pnlColor(num value) => value >= 0 ? TradeosColors.profit : TradeosColors.loss;

String modeLabel(String mode) {
  switch (mode.toLowerCase()) {
    case 'live':
      return 'LIVE';
    case 'simulated':
      return 'SIMULATED';
    default:
      return 'SHADOW';
  }
}

Color modeColor(String mode) {
  switch (mode.toLowerCase()) {
    case 'live':
      return TradeosColors.liveMode;
    case 'simulated':
      return TradeosColors.simulatedMode;
    default:
      return TradeosColors.shadowMode;
  }
}
