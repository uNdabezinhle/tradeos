import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import 'create_bot_wizard.dart';
import '../theme/format.dart';

const _sectionLabels = {
  'long_entry': 'Buy (long entry) when',
  'long_exit': 'Sell (long exit) when',
  'short_entry': 'Short (short entry) when',
  'short_exit': 'Cover (short exit) when',
};

/// Saved no-code strategies plus starter templates.
class StrategyLibraryScreen extends StatefulWidget {
  const StrategyLibraryScreen({super.key});

  @override
  State<StrategyLibraryScreen> createState() => _StrategyLibraryScreenState();
}

class _StrategyLibraryScreenState extends State<StrategyLibraryScreen> {
  List<Map<String, dynamic>> saved = [];
  List<Map<String, dynamic>> templates = [];
  bool loading = true;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final p = context.read<PortfolioState>();
    try {
      final cat = await p.loadRulesCatalogue();
      final mine = await p.customStrategies();
      if (!mounted) return;
      setState(() {
        templates = ((cat['templates'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        saved = mine;
        loading = false;
        error = null;
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          loading = false;
          error = e.toString();
        });
      }
    }
  }

  Future<void> _open({Map<String, dynamic>? existing, Map<String, dynamic>? template}) async {
    await Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => StrategyEditorScreen(existing: existing, template: template),
    ));
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Strategy builder')),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _open(),
        icon: const Icon(Icons.add),
        label: const Text('New strategy'),
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(padding: const EdgeInsets.all(16), children: [
          if (loading) const LinearProgressIndicator(),
          if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss)),
          const Text('My strategies', style: TextStyle(fontWeight: FontWeight.w700)),
          if (!loading && saved.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 8),
              child: Text('None yet. Start from a template or build one from scratch.',
                  style: TextStyle(color: TradeosColors.textMuted)),
            ),
          for (final s in saved)
            Card(
              child: ListTile(
                leading: const Icon(Icons.account_tree_outlined),
                title: Text('${s['name']}'),
                subtitle: Text(
                  ((s['explain'] as Map?) ?? {}).values.take(2).join('\n'),
                  maxLines: 3,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontSize: 12),
                ),
                onTap: () => _open(existing: s),
              ),
            ),
          const SizedBox(height: 16),
          const Text('Templates', style: TextStyle(fontWeight: FontWeight.w700)),
          for (final t in templates)
            Card(
              child: ListTile(
                leading: const Icon(Icons.auto_awesome_outlined),
                title: Text('${t['name']}'),
                trailing: const Icon(Icons.chevron_right),
                onTap: () => _open(template: t),
              ),
            ),
          const SizedBox(height: 80),
        ]),
      ),
    );
  }
}

/// Edit one strategy: conditions per section, check, backtest, save, make a bot.
class StrategyEditorScreen extends StatefulWidget {
  const StrategyEditorScreen({super.key, this.existing, this.template});

  final Map<String, dynamic>? existing;
  final Map<String, dynamic>? template;

  @override
  State<StrategyEditorScreen> createState() => _StrategyEditorScreenState();
}

class _Section {
  _Section({this.mode = 'all', List<Map<String, dynamic>>? conds}) : conds = conds ?? [];
  String mode;
  final List<Map<String, dynamic>> conds;
}

class _StrategyEditorScreenState extends State<StrategyEditorScreen> {
  final _name = TextEditingController();
  final Map<String, _Section> sections = {};
  List<Map<String, dynamic>> indicators = [];
  List<Map<String, dynamic>> ops = [];
  Map<String, dynamic>? explain;
  Map<String, dynamic>? backtest;
  String? savedId;
  String? error;
  bool busy = false;
  String symbol = 'BTC/USDT';
  String interval = '1h';

  @override
  void initState() {
    super.initState();
    final src = widget.existing ?? widget.template;
    _name.text = '${src?['name'] ?? ''}';
    savedId = widget.existing?['id']?.toString();
    final rules = Map<String, dynamic>.from((src?['rules'] as Map?) ?? {});
    for (final key in _sectionLabels.keys) {
      final node = rules[key] as Map?;
      if (node == null) continue;
      final mode = node.containsKey('any') ? 'any' : 'all';
      final items = (node[mode] as List? ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
      sections[key] = _Section(mode: mode, conds: items);
    }
    if (sections.isEmpty) sections['long_entry'] = _Section();
    _loadCatalogue();
  }

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  Future<void> _loadCatalogue() async {
    try {
      final cat = await context.read<PortfolioState>().loadRulesCatalogue();
      if (!mounted) return;
      setState(() {
        indicators = ((cat['indicators'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        ops = ((cat['ops'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
      });
      if (sections.values.any((s) => s.conds.isNotEmpty)) _check(silent: true);
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    }
  }

  Map<String, dynamic> _rules() => {
        for (final e in sections.entries)
          if (e.value.conds.isNotEmpty) e.key: {e.value.mode: e.value.conds},
      };

  Map<String, dynamic> _defaultOperand(String ind) {
    final spec = indicators.firstWhere((i) => i['key'] == ind, orElse: () => {'params': []});
    return {
      'ind': ind,
      for (final p in (spec['params'] as List? ?? [])) '${(p as Map)['name']}': p['default'],
    };
  }

  void _addCondition(String section) {
    setState(() {
      sections[section]!.conds.add({
        'left': _defaultOperand('close'),
        'op': '>',
        'right': _defaultOperand('sma'),
      });
      explain = null;
    });
  }

  Future<void> _check({bool silent = false}) async {
    try {
      final r = await context.read<PortfolioState>().validateRules(_rules());
      if (!mounted) return;
      setState(() {
        explain = Map<String, dynamic>.from((r['explain'] as Map?) ?? {});
        error = null;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        explain = null;
        if (!silent) error = e.toString();
      });
    }
  }

  Future<void> _save() async {
    final name = _name.text.trim();
    if (name.isEmpty) {
      setState(() => error = 'Give the strategy a name.');
      return;
    }
    setState(() => busy = true);
    final messenger = ScaffoldMessenger.of(context);
    try {
      final r = await context
          .read<PortfolioState>()
          .saveCustomStrategy({'name': name, 'rules': _rules()}, id: savedId);
      if (!mounted) return;
      setState(() {
        savedId = '${r['id']}';
        explain = Map<String, dynamic>.from((r['explain'] as Map?) ?? {});
        error = null;
      });
      messenger.showSnackBar(const SnackBar(content: Text('Strategy saved.')));
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _backtest() async {
    setState(() {
      busy = true;
      backtest = null;
      error = null;
    });
    try {
      final r = await context.read<PortfolioState>().runBacktest({
        'strategy_key': 'custom_rules',
        'strategy_params': {'rules': _rules()},
        'symbol': symbol,
        'interval': interval,
        'venue': 'binance',
        'allow_short': sections.containsKey('short_entry') && sections['short_entry']!.conds.isNotEmpty,
        'use_synthetic': false,
        'bars': 500,
      });
      if (mounted) setState(() => backtest = r);
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _delete() async {
    final id = savedId;
    if (id == null) return;
    await context.read<PortfolioState>().deleteCustomStrategy(id);
    if (mounted) Navigator.of(context).pop();
  }

  Future<void> _makeBot() async {
    await _save();
    if (savedId == null || !mounted) return;
    await Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => CreateBotWizard(customStrategy: {
        'id': savedId,
        'name': _name.text.trim(),
        'rules': _rules(),
        'explain': explain ?? {},
      }),
    ));
  }

  // ------------------------------------------------------------------ widgets
  Widget _operandEditor(Map<String, dynamic> cond, String side, {bool allowNumber = false}) {
    final op = Map<String, dynamic>.from(cond[side] as Map? ?? {});
    final isNumber = op.containsKey('value');
    final spec = indicators.firstWhere((i) => i['key'] == op['ind'], orElse: () => {'params': []});
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(children: [
        if (allowNumber)
          Padding(
            padding: const EdgeInsets.only(right: 8),
            child: ChoiceChip(
              label: Text(isNumber ? '123' : 'f(x)'),
              selected: false,
              onSelected: (_) => setState(() {
                cond[side] = isNumber ? _defaultOperand('sma') : {'value': 0};
                explain = null;
              }),
            ),
          ),
        Expanded(
          child: isNumber
              ? TextFormField(
                  key: ValueKey('${identityHashCode(cond)}-$side-num'),
                  initialValue: '${op['value']}',
                  keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
                  decoration: const InputDecoration(labelText: 'Number', isDense: true),
                  onChanged: (v) {
                    cond[side] = {'value': num.tryParse(v) ?? 0};
                    explain = null;
                  },
                )
              : DropdownButtonFormField<String>(
                  value: indicators.any((i) => i['key'] == op['ind']) ? '${op['ind']}' : null,
                  isExpanded: true,
                  decoration: const InputDecoration(isDense: true, labelText: 'Indicator'),
                  items: [
                    for (final i in indicators)
                      DropdownMenuItem(value: '${i['key']}', child: Text('${i['label']}')),
                  ],
                  onChanged: (v) => setState(() {
                    if (v != null) cond[side] = _defaultOperand(v);
                    explain = null;
                  }),
                ),
        ),
      ]),
      if (!isNumber)
        Wrap(spacing: 8, children: [
          for (final p in [...(spec['params'] as List? ?? []), {'name': 'offset', 'integer': true}])
            SizedBox(
              width: 86,
              child: TextFormField(
                key: ValueKey('${identityHashCode(cond)}-$side-${op['ind']}-${(p as Map)['name']}'),
                initialValue: '${op[p['name']] ?? (p['name'] == 'offset' ? 0 : '')}',
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: InputDecoration(
                  labelText: p['name'] == 'offset' ? 'bars ago' : '${p['name']}',
                  isDense: true,
                ),
                onChanged: (v) {
                  final parsed = p['integer'] == true ? int.tryParse(v) : num.tryParse(v);
                  final m = Map<String, dynamic>.from(cond[side] as Map);
                  if (parsed != null) m['${p['name']}'] = parsed;
                  cond[side] = m;
                  explain = null;
                },
              ),
            ),
        ]),
    ]);
  }

  Widget _conditionCard(String section, int index) {
    final cond = sections[section]!.conds[index];
    final nested = cond.containsKey('all') || cond.containsKey('any');
    if (nested) {
      return Card(
        child: ListTile(
          title: const Text('Nested group (edit via API)'),
          trailing: IconButton(
            icon: const Icon(Icons.delete_outline),
            onPressed: () => setState(() => sections[section]!.conds.removeAt(index)),
          ),
        ),
      );
    }
    final trend = cond['op'] == 'rising' || cond['op'] == 'falling';
    return Card(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 8, 4, 12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(child: _operandEditor(cond, 'left')),
            IconButton(
              tooltip: 'Remove',
              icon: const Icon(Icons.close, size: 18),
              onPressed: () => setState(() {
                sections[section]!.conds.removeAt(index);
                explain = null;
              }),
            ),
          ]),
          const SizedBox(height: 8),
          DropdownButtonFormField<String>(
            value: ops.any((o) => o['key'] == cond['op']) ? '${cond['op']}' : null,
            isExpanded: true,
            decoration: const InputDecoration(isDense: true),
            items: [
              for (final o in ops) DropdownMenuItem(value: '${o['key']}', child: Text('${o['label']}')),
            ],
            onChanged: (v) => setState(() {
              if (v == null) return;
              cond['op'] = v;
              if (v == 'rising' || v == 'falling') {
                cond.remove('right');
                cond['bars'] = cond['bars'] ?? 2;
              } else {
                cond.remove('bars');
                cond['right'] = cond['right'] ?? {'value': 0};
              }
              explain = null;
            }),
          ),
          const SizedBox(height: 8),
          if (trend)
            SizedBox(
              width: 120,
              child: TextFormField(
                initialValue: '${cond['bars'] ?? 2}',
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(labelText: 'bars', isDense: true),
                onChanged: (v) {
                  cond['bars'] = int.tryParse(v) ?? 2;
                  explain = null;
                },
              ),
            )
          else
            _operandEditor(cond, 'right', allowNumber: true),
        ]),
      ),
    );
  }

  Widget _section(String key) {
    final sec = sections[key];
    if (sec == null) {
      return Align(
        alignment: Alignment.centerLeft,
        child: TextButton.icon(
          onPressed: () => setState(() => sections[key] = _Section()),
          icon: const Icon(Icons.add),
          label: Text(_sectionLabels[key]!.replaceFirst(' when', ' rules')),
        ),
      );
    }
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const SizedBox(height: 12),
      Row(children: [
        Expanded(child: Text(_sectionLabels[key]!, style: const TextStyle(fontWeight: FontWeight.w700))),
        SegmentedButton<String>(
          showSelectedIcon: false,
          segments: const [
            ButtonSegment(value: 'all', label: Text('ALL')),
            ButtonSegment(value: 'any', label: Text('ANY')),
          ],
          selected: {sec.mode},
          onSelectionChanged: (s) => setState(() {
            sec.mode = s.first;
            explain = null;
          }),
        ),
        if (key != 'long_entry')
          IconButton(
            tooltip: 'Remove section',
            icon: const Icon(Icons.delete_outline, size: 18),
            onPressed: () => setState(() {
              sections.remove(key);
              explain = null;
            }),
          ),
      ]),
      for (var i = 0; i < sec.conds.length; i++) _conditionCard(key, i),
      TextButton.icon(
        onPressed: indicators.isEmpty ? null : () => _addCondition(key),
        icon: const Icon(Icons.add),
        label: const Text('Add condition'),
      ),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    final metrics = Map<String, dynamic>.from((backtest?['metrics'] as Map?) ?? {});
    return Scaffold(
      appBar: AppBar(
        title: Text(savedId == null ? 'New strategy' : 'Edit strategy'),
        actions: [
          if (savedId != null)
            IconButton(tooltip: 'Delete', onPressed: busy ? null : _delete, icon: const Icon(Icons.delete_outline)),
          IconButton(tooltip: 'Save', onPressed: busy ? null : _save, icon: const Icon(Icons.save_outlined)),
        ],
      ),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        TextField(controller: _name, decoration: const InputDecoration(labelText: 'Strategy name')),
        for (final key in _sectionLabels.keys) _section(key),
        const SizedBox(height: 12),
        if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss)),
        OutlinedButton.icon(
          onPressed: busy ? null : _check,
          icon: const Icon(Icons.fact_check_outlined),
          label: const Text('Check rules'),
        ),
        if (explain != null)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                for (final e in explain!.entries) ...[
                  Text(_sectionLabels[e.key] ?? e.key,
                      style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 12)),
                  Text('${e.value}', style: const TextStyle(fontSize: 13)),
                  const SizedBox(height: 6),
                ],
              ]),
            ),
          ),
        const Divider(height: 32),
        const Text('Test it', style: TextStyle(fontWeight: FontWeight.w700)),
        Row(children: [
          Expanded(
            child: TextFormField(
              initialValue: symbol,
              decoration: const InputDecoration(labelText: 'Pair', isDense: true),
              onChanged: (v) => symbol = v.trim().toUpperCase(),
            ),
          ),
          const SizedBox(width: 12),
          DropdownButton<String>(
            value: interval,
            items: const [
              DropdownMenuItem(value: '15m', child: Text('15m')),
              DropdownMenuItem(value: '1h', child: Text('1h')),
              DropdownMenuItem(value: '4h', child: Text('4h')),
              DropdownMenuItem(value: '1d', child: Text('1d')),
            ],
            onChanged: (v) => setState(() => interval = v ?? '1h'),
          ),
        ]),
        const SizedBox(height: 8),
        FilledButton.tonalIcon(
          onPressed: busy ? null : _backtest,
          icon: busy
              ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
              : const Icon(Icons.science_outlined),
          label: const Text('Backtest last 500 bars'),
        ),
        if (metrics.isNotEmpty)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Text(
                'Return ${metrics['total_return_pct']}% · trades ${metrics['trades']} · '
                'win rate ${metrics['win_rate_pct']}% · max drawdown ${metrics['max_drawdown_pct']}% · '
                'fees ${fmtAmount(metrics['fees_paid'])}\n${backtest?['disclaimer'] ?? 'Simulated; past results don\'t guarantee future profit.'}',
                style: tabular(const TextStyle(fontSize: 13)),
              ),
            ),
          ),
        const SizedBox(height: 16),
        FilledButton.icon(
          onPressed: busy ? null : _makeBot,
          icon: const Icon(Icons.smart_toy_outlined),
          label: const Text('Create a bot from this'),
        ),
        const SizedBox(height: 8),
        const Text(
          'New bots start on the demo wallet. Share it later from the bot page: '
          'marketplace listings can keep your rules private.',
          style: TextStyle(fontSize: 12, color: TradeosColors.textMuted),
        ),
      ]),
    );
  }
}
