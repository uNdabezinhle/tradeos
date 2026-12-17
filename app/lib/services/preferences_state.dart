import 'package:flutter/foundation.dart';

import '../theme/format.dart';
import 'auth_state.dart';

/// The signed-in user's preferences (Settings → Trading preferences).
/// Loaded once after sign-in; screens read it for defaults and ZAR display.
class PreferencesState extends ChangeNotifier {
  PreferencesState(this.auth);

  final AuthState auth;
  Map<String, dynamic> data = {};
  bool loaded = false;
  String? _loadedFor;

  int get decimals => int.tryParse('${data['decimals'] ?? 4}') ?? 4;

  String get displayCurrency => '${data['display_currency'] ?? 'USDT'}';
  bool get showZar => displayCurrency == 'ZAR' && usdtZar != null;
  double? get usdtZar => toDouble(data['usdtzar']);

  String get defaultVenue => '${data['default_venue'] ?? 'paper'}';
  String get defaultInterval => '${data['default_interval'] ?? '1h'}';
  String get defaultAllocation => fmtAmount(data['default_allocation'] ?? '1000', decimals: 2);
  String get defaultStopLoss => _pct(data['default_stop_loss_pct']);
  String get defaultTakeProfit => _pct(data['default_take_profit_pct']);

  String _pct(dynamic v) {
    final d = toDouble(v);
    if (d == null) return '';
    return d == d.roundToDouble() ? d.toInt().toString() : d.toString();
  }

  /// "≈ R 18 250.00" for a USDT amount, or null when ZAR display is off.
  String? zar(dynamic usdt) {
    final rate = usdtZar;
    final v = toDouble(usdt);
    if (displayCurrency != 'ZAR' || rate == null || v == null) return null;
    return '≈ R${fmtAmount(v * rate, decimals: 2)}';
  }

  /// Called whenever auth changes: loads for a new user, clears on sign-out.
  void onAuthChanged() {
    final id = auth.user?['id']?.toString();
    if (id == null) {
      if (_loadedFor != null) {
        _loadedFor = null;
        data = {};
        loaded = false;
        NumberDisplay.decimals = 4;
        notifyListeners();
      }
      return;
    }
    if (id != _loadedFor) {
      _loadedFor = id;
      load();
    }
  }

  Future<void> load() async {
    try {
      final raw = await auth.api.get('/api/v1/auth/preferences/');
      data = Map<String, dynamic>.from(raw as Map);
      loaded = true;
      NumberDisplay.decimals = decimals;
      notifyListeners();
    } catch (_) {
      // Older server or offline: keep built-in defaults
    }
  }

  Future<void> save(Map<String, dynamic> changes) async {
    final raw = await auth.api.patch('/api/v1/auth/preferences/', body: changes);
    data = Map<String, dynamic>.from(raw as Map);
    loaded = true;
    NumberDisplay.decimals = decimals;
    notifyListeners();
  }
}
