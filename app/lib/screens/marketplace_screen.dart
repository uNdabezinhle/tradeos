import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../services/api_client.dart';
import '../services/portfolio_state.dart';
import '../theme/tokens.dart';
import '../theme/format.dart';
import '../widgets/paystack_checkout.dart';
import 'competitions_screen.dart';
import 'creator_payout_screen.dart';
import 'pools_screen.dart';

/// How a listing charges, in one line.
String priceLabel(Map<String, dynamic> l) {
  switch ('${l['price_type'] ?? 'profit_share'}') {
    case 'free':
      return 'Free to copy';
    case 'one_off':
      return 'R${fmtAmount(l['price_zar'], decimals: 2)} once';
    case 'monthly':
      return 'R${fmtAmount(l['price_zar'], decimals: 2)} per 30 days';
    default:
      return 'Creator fee: ${l['commission_pct']}% of profits';
  }
}

String ratingLabel(Map<String, dynamic> l) {
  final r = l['rating'] is Map ? Map<String, dynamic>.from(l['rating'] as Map) : null;
  if (r == null || r['average'] == null) return 'No reviews yet';
  return '★ ${r['average']} (${r['count']})';
}

/// Browse bots other traders share, copy one onto your demo wallet, and see
/// what your own listings earn.
class MarketplaceScreen extends StatefulWidget {
  const MarketplaceScreen({super.key});

  @override
  State<MarketplaceScreen> createState() => _MarketplaceScreenState();
}

class _MarketplaceScreenState extends State<MarketplaceScreen> {
  String sort = 'return';
  Map<String, dynamic>? data;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await context.read<PortfolioState>().marketplaceListings(sort: sort);
      if (mounted) {
        setState(() {
        data = d;
        error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => error = e is ApiException ? e.message : e.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    final rows = ((data?['results'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    return DefaultTabController(
      length: 3,
      child: Scaffold(
      appBar: AppBar(
        title: const Text('Community'),
        bottom: const TabBar(
          isScrollable: true,
          tabs: [Tab(text: 'Bot marketplace'), Tab(text: 'Pools'), Tab(text: 'Contests')],
        ),
        actions: [
          IconButton(
            tooltip: 'My earnings & copies',
            icon: const Icon(Icons.payments_outlined),
            onPressed: () => Navigator.of(context)
                .push(MaterialPageRoute(builder: (_) => const MarketplaceEarningsScreen())),
          ),
        ],
      ),
      body: TabBarView(children: [
       RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Wrap(spacing: 8, children: [
              for (final s in const {'return': 'Best return', 'copies': 'Most copied', 'commission': 'Lowest fee'}.entries)
                ChoiceChip(
                  label: Text(s.value),
                  selected: sort == s.key,
                  onSelected: (_) {
                    setState(() => sort = s.key);
                    _load();
                  },
                ),
            ]),
            const SizedBox(height: 8),
            if (data != null)
              Text('${data!['disclaimer']}',
                  style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
            if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss)),
            if (data == null && error == null)
              const Padding(padding: EdgeInsets.all(32), child: Center(child: CircularProgressIndicator())),
            if (data != null && rows.isEmpty)
              const Padding(
                padding: EdgeInsets.all(24),
                child: Text('No bots listed yet. Share one of yours from its bot page.',
                    style: TextStyle(color: TradeosColors.textMuted)),
              ),
            for (final l in rows) _ListingCard(listing: l, onChanged: _load),
          ],
        ),
      ),
       const PoolsTab(),
        const ContestsTab(),
      ]),
    ),
    );
  }
}

class _ListingCard extends StatelessWidget {
  const _ListingCard({required this.listing, required this.onChanged});

  final Map<String, dynamic> listing;
  final Future<void> Function() onChanged;

  @override
  Widget build(BuildContext context) {
    final bot = Map<String, dynamic>.from(listing['bot'] as Map);
    final tr = Map<String, dynamic>.from(listing['track_record'] as Map);
    final ret = double.tryParse('${tr['total_return_pct']}') ?? 0;
    return Card(
      child: InkWell(
        onTap: () async {
          await Navigator.of(context).push(MaterialPageRoute(
              builder: (_) => ListingDetailScreen(listing: listing)));
          onChanged();
        },
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Expanded(
                child: Text('${listing['title']}',
                    style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
              ),
              Text('${ret >= 0 ? '+' : ''}${tr['total_return_pct']}%',
                  style: tabular(TextStyle(
                      fontWeight: FontWeight.w700,
                      color: ret >= 0 ? TradeosColors.profit : TradeosColors.loss))),
            ]),
            const SizedBox(height: 2),
            Text(
              'by ${listing['creator']}${listing['is_mine'] == true ? ' (you)' : ''} · '
              '${bot['strategy_name']} · ${bot['symbol']} · ${bot['interval']}',
              style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted),
            ),
            const SizedBox(height: 6),
            Text(
              '${tr['record_type'] == 'live' ? 'LIVE record' : 'Demo record'} · ${tr['days']} days · '
              '${tr['closed_trades']} trades · max drawdown ${tr['max_drawdown_pct']}% · '
              '${listing['copies']} copies',
              style: tabular(const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
            ),
            const SizedBox(height: 4),
            Row(children: [
              Expanded(
                child: Text(priceLabel(listing),
                    style: const TextStyle(fontSize: 12, color: TradeosColors.warning)),
              ),
              Text(ratingLabel(listing),
                  style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
            ]),
          ]),
        ),
      ),
    );
  }
}

class ListingDetailScreen extends StatefulWidget {
  const ListingDetailScreen({super.key, required this.listing});

  final Map<String, dynamic> listing;

  @override
  State<ListingDetailScreen> createState() => _ListingDetailScreenState();
}

class _ListingDetailScreenState extends State<ListingDetailScreen> {
  bool busy = false;
  String? message;
  late Map<String, dynamic> listing = widget.listing;
  List<Map<String, dynamic>> reviews = [];
  bool canReview = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _refresh();
      _loadReviews();
    });
  }

  bool get _paid => listing['price_type'] == 'one_off' || listing['price_type'] == 'monthly';
  bool get _hasAccess =>
      !_paid || listing['is_mine'] == true ||
      (listing['my_access'] is Map && (listing['my_access'] as Map)['active'] == true);

  Future<void> _refresh() async {
    try {
      final raw = await context.read<PortfolioState>().api
          .get('/api/v1/marketplace/listings/${listing['id']}/');
      if (mounted) setState(() => listing = Map<String, dynamic>.from(raw as Map));
    } catch (_) {}
  }

  Future<void> _loadReviews() async {
    try {
      final raw = Map<String, dynamic>.from(await context.read<PortfolioState>().api
          .get('/api/v1/marketplace/listings/${listing['id']}/reviews/') as Map);
      if (!mounted) return;
      setState(() {
        reviews = (raw['reviews'] as List? ?? [])
            .map((e) => Map<String, dynamic>.from(e as Map))
            .toList();
        canReview = raw['can_review'] == true;
      });
    } catch (_) {}
  }

  Future<void> _buy() async {
    final api = context.read<PortfolioState>().api;
    setState(() {
      busy = true;
      message = null;
    });
    try {
      final r = Map<String, dynamic>.from(
          await api.post('/api/v1/marketplace/listings/${listing['id']}/buy/') as Map);
      if (!mounted) return;
      final ok = await payWithPaystack(
        context,
        url: '${r['authorization_url']}',
        description: '“${listing['title']}”',
        sandbox: r['sandbox'] == true,
        verify: () async {
          await api.post('/api/v1/billing/purchases/${r['reference']}/verify/');
        },
      );
      await _refresh();
      if (ok && mounted) setState(() => message = 'Paid. You can copy it now.');
    } catch (e) {
      if (mounted) setState(() => message = e is ApiException ? e.message : e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _review() async {
    int rating = 5;
    final comment = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, set) => AlertDialog(
          title: const Text('Rate this strategy'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            Row(mainAxisAlignment: MainAxisAlignment.center, children: [
              for (var i = 1; i <= 5; i++)
                IconButton(
                  onPressed: () => set(() => rating = i),
                  icon: Icon(i <= rating ? Icons.star : Icons.star_border,
                      color: TradeosColors.warning),
                ),
            ]),
            TextField(
              controller: comment,
              maxLength: 500,
              maxLines: 3,
              decoration: const InputDecoration(labelText: 'What worked, what didn\'t (optional)'),
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Post')),
          ],
        ),
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await context.read<PortfolioState>().api.post(
          '/api/v1/marketplace/listings/${listing['id']}/reviews/',
          body: {'rating': rating, 'comment': comment.text.trim()});
      await _loadReviews();
      await _refresh();
    } catch (e) {
      if (mounted) setState(() => message = e.toString());
    }
  }

  Future<void> _copy() async {
    final name = TextEditingController(text: '${widget.listing['title']}');
    final alloc = TextEditingController(text: '1000');
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Copy this bot'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          Text(
            listing['price_type'] == 'profit_share'
                ? 'Your copy starts on your demo wallet like any bot. If it later goes live, '
                    '${listing['creator']} earns ${listing['commission_pct']}% of its profits '
                    'above its previous best. That rate is locked for your copy.'
                : 'Your copy starts on your demo wallet like any bot.',
            style: const TextStyle(fontSize: 13),
          ),
          TextField(controller: name, decoration: const InputDecoration(labelText: 'Bot name')),
          TextField(
            controller: alloc,
            keyboardType: TextInputType.number,
            decoration: const InputDecoration(labelText: 'Allocate from wallet (USDT)'),
          ),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Copy')),
        ],
      ),
    );
    if (ok != true) return;
    setState(() {
        busy = true;
        message = null;
      });
    try {
      await context.read<PortfolioState>()
          .copyListing('${widget.listing['id']}', name: name.text.trim(), allocation: alloc.text.trim());
      if (mounted) setState(() => message = 'Copied. Find it in your portfolio (demo).');
    } catch (e) {
      if (mounted) setState(() => message = e is ApiException ? e.message : e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _setStatus(String status) async {
    setState(() => busy = true);
    try {
      await context.read<PortfolioState>().updateListing('${widget.listing['id']}', {'status': status});
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) {
        setState(() {
        message = e.toString();
        busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final l = listing;
    final bot = Map<String, dynamic>.from(l['bot'] as Map);
    final tr = Map<String, dynamic>.from(l['track_record'] as Map);
    Widget kv(String k, String v) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 3),
          child: Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
            Text(k, style: const TextStyle(color: TradeosColors.textMuted, fontSize: 13)),
            Flexible(child: Text(v, textAlign: TextAlign.right, style: tabular(const TextStyle(fontSize: 13)))),
          ]),
        );
    final params = bot['strategy_params'];
    return Scaffold(
      appBar: AppBar(title: Text('${l['title']}')),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        Text('by ${l['creator']}', style: const TextStyle(color: TradeosColors.textMuted)),
        if ('${l['description']}'.isNotEmpty) ...[
          const SizedBox(height: 8),
          Text('${l['description']}'),
        ],
        const SizedBox(height: 12),
        Card(child: Padding(padding: const EdgeInsets.all(14), child: Column(children: [
          kv('Record', tr['record_type'] == 'live' ? 'Live trading' : 'Demo (simulated fills)'),
          kv('Return', '${tr['total_return_pct']}%'),
          kv('Max drawdown', '${tr['max_drawdown_pct']}%'),
          kv('Completed trades', '${tr['closed_trades']}'),
          kv('Win rate', tr['win_rate_pct'] == null ? '—' : '${tr['win_rate_pct']}%'),
          kv('Profit factor', '${tr['profit_factor'] ?? '—'}'),
          kv('History', '${tr['days']} days'),
        ]))),
        Card(child: Padding(padding: const EdgeInsets.all(14), child: Column(children: [
          kv('Strategy', '${bot['strategy_name']}'),
          kv('Market', '${bot['symbol']} on ${bot['venue']} · ${bot['interval']}'),
          kv('Settings', params == null ? 'Private (runs, not shown)' : '$params'),
          kv('Stop-loss / take-profit', '${bot['stop_loss_pct'] ?? '—'}% / ${bot['take_profit_pct'] ?? '—'}%'),
          kv('Direction', bot['allow_short'] == true ? 'Long & short' : 'Long only'),
          kv('Price', priceLabel(l)),
          kv('Reviews', ratingLabel(l)),
          kv('Copies', '${l['copies']}'),
        ]))),
        const SizedBox(height: 12),
        if (l['is_mine'] == true)
          OutlinedButton(
            onPressed: busy ? null : () => _setStatus(l['status'] == 'published' ? 'unlisted' : 'published'),
            child: Text(l['status'] == 'published' ? 'Unlist (copies keep running)' : 'Publish again'),
          )
        else if (!_hasAccess)
          ElevatedButton.icon(
            onPressed: busy ? null : _buy,
            icon: const Icon(Icons.shopping_cart_outlined),
            label: Text(l['price_type'] == 'monthly'
                ? 'Rent for R${fmtAmount(l['price_zar'], decimals: 2)} / 30 days'
                : 'Buy for R${fmtAmount(l['price_zar'], decimals: 2)}'),
          )
        else ...[
          if (_paid && l['my_access'] is Map && (l['my_access'] as Map)['expires_at'] != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Text(
                  'Rented until ${'${(l['my_access'] as Map)['expires_at']}'.split('T').first}',
                  style: const TextStyle(fontSize: 12, color: TradeosColors.textMuted)),
            ),
          ElevatedButton.icon(
            onPressed: busy ? null : _copy,
            icon: const Icon(Icons.copy_all),
            label: const Text('Copy to my demo wallet'),
          ),
          if (l['price_type'] == 'monthly')
            TextButton(
              onPressed: busy ? null : _buy,
              child: const Text('Extend rent by 30 days'),
            ),
        ],
        if (message != null) ...[
          const SizedBox(height: 8),
          Text(message!, style: const TextStyle(color: TradeosColors.warning)),
        ],
        const SizedBox(height: 20),
        Row(children: [
          const Expanded(
              child: Text('Reviews', style: TextStyle(fontWeight: FontWeight.w700))),
          if (canReview)
            TextButton(onPressed: _review, child: const Text('Write a review')),
        ]),
        if (reviews.isEmpty)
          const Text('No reviews yet.',
              style: TextStyle(color: TradeosColors.textMuted, fontSize: 12)),
        for (final r in reviews)
          ListTile(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: Text('${'★' * ((r['rating'] as num?)?.toInt() ?? 0)}  ${r['by']}'),
            subtitle: '${r['comment'] ?? ''}'.isEmpty ? null : Text('${r['comment']}'),
          ),
        const SizedBox(height: 12),
        const Text(
          'Past results, especially simulated ones, don\'t guarantee future profit.',
          style: TextStyle(fontSize: 11, color: TradeosColors.textMuted),
        ),
      ]),
    );
  }
}

class MarketplaceEarningsScreen extends StatefulWidget {
  const MarketplaceEarningsScreen({super.key});

  @override
  State<MarketplaceEarningsScreen> createState() => _MarketplaceEarningsScreenState();
}

class _MarketplaceEarningsScreenState extends State<MarketplaceEarningsScreen> {
  Map<String, dynamic>? earnings;
  Map<String, dynamic>? copies;
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final p = context.read<PortfolioState>();
    try {
      final e = await p.marketplaceEarnings();
      final c = await p.marketplaceCopies();
      if (mounted) {
        setState(() {
        earnings = e;
        copies = c;
        });
      }
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    }
  }

  bool busy = false;

  Future<void> _run(Future<String> Function() action) async {
    setState(() => busy = true);
    final messenger = ScaffoldMessenger.of(context);
    try {
      final msg = await action();
      messenger.showSnackBar(SnackBar(content: Text(msg)));
    } catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.toString())));
    } finally {
      if (mounted) setState(() => busy = false);
    }
    await _load();
  }

  Future<void> _payNow() => _run(() async {
        final r = await context.read<PortfolioState>().settleCommission();
        return 'Paid ${r['paid']} USDT (${r['settled']} charges). Outstanding ${r['outstanding']}.';
      });

  Future<void> _waive(String id) => _run(() async {
        await context.read<PortfolioState>().waiveCommission(id);
        return 'Commission waived.';
      });

  @override
  Widget build(BuildContext context) {
    final listings = ((earnings?['listings'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map));
    final recent = ((earnings?['recent'] as List?) ?? [])
        .map((e) => Map<String, dynamic>.from(e as Map))
        .where((c) => c['status'] == 'accrued');
    final unpaid = ((copies?['unpaid'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map));
    final mine = ((copies?['copies'] as List?) ?? []).map((e) => Map<String, dynamic>.from(e as Map));
    return Scaffold(
      appBar: AppBar(title: const Text('Earnings & copies')),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        if (error != null) Text(error!, style: const TextStyle(color: TradeosColors.loss)),
        Row(children: [
          const Expanded(
              child: Text('As a creator', style: TextStyle(fontWeight: FontWeight.w700))),
          TextButton.icon(
            onPressed: () => Navigator.of(context)
                .push(MaterialPageRoute(builder: (_) => const CreatorPayoutScreen())),
            icon: const Icon(Icons.account_balance, size: 18),
            label: const Text('Payout account'),
          ),
        ]),
        if (earnings != null) ...[
          Text('Accrued ${fmtAmount(earnings!['total_accrued'])} · settled ${fmtAmount(earnings!['total_settled'])} USDT '
              '(platform keeps ${earnings!['platform_share_pct']}%)',
              style: tabular(const TextStyle(fontSize: 13))),
          Text('${earnings!['note']}', style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
        ],
        for (final l in listings)
          ListTile(
            contentPadding: EdgeInsets.zero,
            title: Text('${l['title']} · ${priceLabel(Map<String, dynamic>.from(l))}'),
            subtitle: Text('${l['copies']} copies (${l['live_copies']} live) · ${l['status']}'
                '${(l['sales'] ?? 0) != 0 ? ' · ${l['sales']} sales, you get R${l['sales_creator_zar']}' : ''}'
                '${(l['test_sales'] ?? 0) != 0 ? ' · ${l['test_sales']} test sales' : ''}'),
            trailing: Text('${l['accrued']}', style: tabular(const TextStyle(color: TradeosColors.profit))),
          ),
        for (final c in recent)
          ListTile(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: Text('Unpaid ${fmtAmount(c['creator_amount'])} USDT · ${c['listing_title']}'),
            subtitle: (c['last_failure'] ?? '').toString().isEmpty
                ? null
                : Text('${c['last_failure']}', style: const TextStyle(fontSize: 11)),
            trailing: TextButton(
              onPressed: busy ? null : () => _waive('${c['id']}'),
              child: const Text('Waive'),
            ),
          ),
        const Divider(height: 32),
        const Text('Bots I copied', style: TextStyle(fontWeight: FontWeight.w700)),
        if (copies != null && unpaid.isNotEmpty) ...[
          Text(
            'Commission owed: ${fmtAmount(copies!['total_owed'])} USDT'
            '${copies!['overdue'] == true ? ' · OVERDUE (no new copies or live promotions until paid)' : ''}',
            style: tabular(TextStyle(
              fontSize: 13,
              color: copies!['overdue'] == true ? TradeosColors.loss : null,
            )),
          ),
          Text('Paid from your wallet cash, oldest first. Unpaid for ${copies!['grace_days']} days counts as overdue.',
              style: const TextStyle(fontSize: 11, color: TradeosColors.textMuted)),
          Align(
            alignment: Alignment.centerLeft,
            child: FilledButton(onPressed: busy ? null : _payNow, child: const Text('Pay now')),
          ),
        ],
        for (final c in mine)
          ListTile(
            contentPadding: EdgeInsets.zero,
            title: Text('${c['name']}'),
            subtitle: Text('from "${c['listing_title']}" · ${c['commission_pct']}% · ${c['execution_mode']}'),
            trailing: Text(
              c['execution_mode'] == 'live' ? 'owed ${c['owed']}' : 'demo ≈ ${c['demo_preview']}',
              style: tabular(const TextStyle(fontSize: 12)),
            ),
          ),
        if (copies != null && mine.isEmpty)
          const Text('None yet.', style: TextStyle(color: TradeosColors.textMuted)),
      ]),
    );
  }
}
