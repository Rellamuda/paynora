import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../services/api_service.dart';
import '../services/receipt_pdf_service.dart';
import '../theme/design_tokens.dart';
import 'send_screen.dart';
import 'local_transfer_screen.dart';
import 'bills_screen.dart';
import 'wallets_screen.dart';
import 'exchange_screen.dart';
import 'recipients_screen.dart';
import 'transactions_screen.dart';
import 'login_screen.dart';

class HomeScreen extends StatefulWidget {
  final Function(int)? onNavigateTab;
  const HomeScreen({super.key, this.onNavigateTab});

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  final ApiService _api = ApiService();
  Map<String, dynamic>? _profile;
  List<dynamic> _wallets = [];
  List<dynamic> _transfers = [];
  bool _loading = true;
  bool _hideBalance = false;
  Timer? _autoRefreshTimer;

  final List<Map<String, String>> _corridors = [
    {'pair': 'GBP / NGN', 'rate': '₦1,923.08', 'spread': '0.5%', 'flag': '🇬🇧 ➔ 🇳🇬'},
    {'pair': 'USD / NGN', 'rate': '₦1,538.46', 'spread': '0.5%', 'flag': '🇺🇸 ➔ 🇳🇬'},
    {'pair': 'EUR / NGN', 'rate': '₦1,666.67', 'spread': '0.5%', 'flag': '🇪🇺 ➔ 🇳🇬'},
    {'pair': 'CAD / NGN', 'rate': '₦1,120.50', 'spread': '0.5%', 'flag': '🇨🇦 ➔ 🇳🇬'},
    {'pair': 'AED / NGN', 'rate': '₦418.90', 'spread': '0.5%', 'flag': '🇦🇪 ➔ 🇳🇬'},
  ];

  @override
  void initState() {
    super.initState();
    _loadDashboard();
    _autoRefreshTimer = Timer.periodic(const Duration(seconds: 12), (_) {
      _refreshSilently();
    });
  }

  @override
  void dispose() {
    _autoRefreshTimer?.cancel();
    super.dispose();
  }

  Future<void> _refreshSilently() async {
    if (!mounted || _loading) return;
    try {
      final wallets = await _api.getWallets();
      final transfers = await _api.getTransfers().catchError((_) => <dynamic>[]);
      if (!mounted) return;
      setState(() {
        if (wallets.isNotEmpty) {
          _wallets = wallets.take(2).toList();
        }
        _transfers = transfers;
      });
    } catch (_) {}
  }

  Future<void> _pushAndRefresh(Widget screen) async {
    await Navigator.push(context, MaterialPageRoute(builder: (_) => screen));
    if (mounted) _loadDashboard();
  }

  Future<void> _loadDashboard({bool retriedAfterRefresh = false}) async {
    setState(() => _loading = true);
    try {
      final profile = await _api.getUserProfile();
      final wallets = await _api.getWallets();
      final transfers = await _api.getTransfers().catchError((_) => <dynamic>[]);
      if (!mounted) return;
      setState(() {
        if (profile.isNotEmpty) _profile = profile;
        _wallets = wallets.isNotEmpty
            ? wallets.take(2).toList()
            : [
                {'currency': 'NGN', 'available_balance': '0.00', 'symbol': '₦'},
                {'currency': 'USD', 'available_balance': '0.00', 'symbol': '\$'},
              ];
        _transfers = transfers;
        _loading = false;
      });
    } catch (e) {
      int? statusCode;
      try {
        statusCode = (e as dynamic).response?.statusCode as int?;
      } catch (_) {}

      if (statusCode == 401) {
        await _api.logout();
        if (mounted) {
          Navigator.of(context).pushAndRemoveUntil(
            MaterialPageRoute(builder: (_) => const LoginScreen()),
            (route) => false,
          );
        }
        return;
      }

      if (!mounted) return;
      setState(() {
        _wallets = _wallets.isNotEmpty
            ? _wallets
            : [
                {'currency': 'NGN', 'available_balance': '0.00', 'symbol': '₦'},
                {'currency': 'USD', 'available_balance': '0.00', 'symbol': '\$'},
              ];
        _loading = false;
      });
    }
  }

  Map<String, dynamic> _statusBadgeMeta(String rawState) {
    final s = rawState.toUpperCase();
    if (s == 'COMPLETED') {
      return {'label': 'DELIVERED', 'fg': PayNoraColors.success, 'bg': PayNoraColors.successBg};
    }
    if (s == 'REFUNDED') {
      return {'label': 'REFUNDED', 'fg': PayNoraColors.accentPurple, 'bg': PayNoraColors.accentPurple.withOpacity(0.15)};
    }
    if (s == 'FAILED' || s == 'CANCELLED') {
      return {'label': s, 'fg': PayNoraColors.error, 'bg': PayNoraColors.errorBg};
    }
    return {'label': 'PROCESSING', 'fg': PayNoraColors.warning, 'bg': PayNoraColors.warningBg};
  }

  void _showTransactionDetails(Map<String, dynamic> tx) {
    final isDark = ThemeNotifier.instance.isDarkMode;
    final txId = '${tx['transfer_id'] ?? ''}';
    final state = '${tx['state'] ?? 'COMPLETED'}'.toUpperCase();
    final badge = _statusBadgeMeta(state);
    final canReconcile = txId.startsWith('trf_') && state != 'REFUNDED';
    bool reconciling = false;

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: isDark ? PayNoraColors.darkSurface : Colors.white,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (sheetCtx) {
        return StatefulBuilder(
          builder: (sheetCtx, setSheetState) => Padding(
            padding: const EdgeInsets.fromLTRB(24, 20, 24, 32),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Center(
                  child: Container(
                    width: 44,
                    height: 5,
                    decoration: BoxDecoration(
                      color: Colors.grey.withOpacity(0.3),
                      borderRadius: BorderRadius.circular(10),
                    ),
                  ),
                ),
                const SizedBox(height: 20),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    const Text(
                      'Transaction Receipt',
                      style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
                    ),
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                      decoration: BoxDecoration(
                        color: badge['bg'] as Color,
                        borderRadius: BorderRadius.circular(12),
                      ),
                      child: Text(
                        '● ${badge['label']}',
                        style: TextStyle(color: badge['fg'] as Color, fontWeight: FontWeight.bold, fontSize: 11),
                      ),
                    ),
                  ],
                ),
              const SizedBox(height: 20),
              Container(
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: isDark ? PayNoraColors.darkCard : PayNoraColors.lightCardSubtle,
                  borderRadius: BorderRadius.circular(14),
                ),
                child: Column(
                  children: [
                    _receiptRow('Reference', tx['transfer_id'] ?? 'trf_08d31befd3c1'),
                    const Divider(height: 18),
                    _receiptRow('Recipient', tx['recipient_name'] ?? 'Mike Okafor'),
                    const Divider(height: 18),
                    _receiptRow('Amount Sent', '${tx['source_amount'] ?? '100,000'} ${tx['source_currency'] ?? 'NGN'}'),
                    const Divider(height: 18),
                    _receiptRow('Fee', '${tx['estimated_fee'] ?? '500.00'} ${tx['source_currency'] ?? 'NGN'}'),
                    const Divider(height: 18),
                    _receiptRow('Clearing Rail', 'Instant Faster Payments / NIBSS'),
                  ],
                ),
              ),
              const SizedBox(height: 18),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: () {
                        final ref = '${tx['transfer_id'] ?? 'trf_001'}';
                        final amt = '${tx['source_currency'] ?? 'NGN'} ${tx['source_amount'] ?? '0.00'}';
                        final rows = <List<String>>[
                          ['Reference', ref],
                          ['Recipient / Service', '${tx['recipient_name'] ?? 'Recipient'}'],
                          if ((tx['recipient_account'] ?? '').toString().isNotEmpty)
                            ['Account / Number', '${tx['recipient_account']}'],
                          ['Amount', amt],
                          ['Fee', '${tx['estimated_fee'] ?? '0.00'} ${tx['source_currency'] ?? 'NGN'}'],
                          ['Clearing Rail', '${tx['rail'] ?? 'MerryPay Instant Rail'}'],
                          ['Status', '${tx['state'] ?? 'COMPLETED'}'],
                        ];
                        ReceiptPdfService.shareReceiptPdf(
                          title: 'MerryPay Transaction Receipt',
                          amountDisplay: amt,
                          statusLabel: '${tx['state'] ?? 'COMPLETED'}',
                          reference: ref,
                          rows: rows,
                          token: tx['token']?.toString(),
                          dateText: tx['created_at']?.toString(),
                        );
                      },
                      icon: const Icon(Icons.share_rounded, size: 17, color: PayNoraColors.brandSecondary),
                      label: const Text('Send PDF', style: TextStyle(fontWeight: FontWeight.w800, color: PayNoraColors.brandSecondary)),
                      style: OutlinedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(vertical: 12),
                        side: const BorderSide(color: PayNoraColors.brandSecondary),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: () {
                        final ref = '${tx['transfer_id'] ?? 'trf_001'}';
                        final amt = '${tx['source_currency'] ?? 'NGN'} ${tx['source_amount'] ?? '0.00'}';
                        final rows = <List<String>>[
                          ['Reference', ref],
                          ['Recipient / Service', '${tx['recipient_name'] ?? 'Recipient'}'],
                          if ((tx['recipient_account'] ?? '').toString().isNotEmpty)
                            ['Account / Number', '${tx['recipient_account']}'],
                          ['Amount', amt],
                          ['Fee', '${tx['estimated_fee'] ?? '0.00'} ${tx['source_currency'] ?? 'NGN'}'],
                          ['Clearing Rail', '${tx['rail'] ?? 'MerryPay Instant Rail'}'],
                          ['Status', '${tx['state'] ?? 'COMPLETED'}'],
                        ];
                        ReceiptPdfService.printReceiptPdf(
                          title: 'MerryPay Transaction Receipt',
                          amountDisplay: amt,
                          statusLabel: '${tx['state'] ?? 'COMPLETED'}',
                          reference: ref,
                          rows: rows,
                          token: tx['token']?.toString(),
                          dateText: tx['created_at']?.toString(),
                        );
                      },
                      icon: const Icon(Icons.print_rounded, size: 17, color: PayNoraColors.brandPrimary),
                      label: const Text('Print Receipt', style: TextStyle(fontWeight: FontWeight.w800, color: PayNoraColors.brandPrimary)),
                      style: OutlinedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(vertical: 12),
                        side: const BorderSide(color: PayNoraColors.brandPrimary),
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                      ),
                    ),
                  ),
                ],
              ),
              if (canReconcile) ...[
                const SizedBox(height: 10),
                SizedBox(
                  width: double.infinity,
                  child: OutlinedButton.icon(
                    onPressed: reconciling
                        ? null
                        : () async {
                            setSheetState(() => reconciling = true);
                            try {
                              final res = await _api.reconcileTransfer(txId);
                              if (sheetCtx.mounted) Navigator.pop(sheetCtx);
                              await _loadDashboard();
                              if (mounted) {
                                ScaffoldMessenger.of(context).showSnackBar(
                                  SnackBar(content: Text('${res['message'] ?? 'Transfer status verified.'}')),
                                );
                              }
                            } catch (_) {
                              setSheetState(() => reconciling = false);
                            }
                          },
                    icon: reconciling
                        ? const SizedBox(width: 15, height: 15, child: CircularProgressIndicator(strokeWidth: 2))
                        : const Icon(Icons.sync_problem_rounded, size: 17, color: PayNoraColors.warning),
                    label: const Text(
                      'Not received by bank? Verify Status / Refund',
                      style: TextStyle(fontWeight: FontWeight.w700, fontSize: 12, color: PayNoraColors.warning),
                    ),
                    style: OutlinedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 11),
                      side: const BorderSide(color: PayNoraColors.warning),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                    ),
                  ),
                ),
              ],
              const SizedBox(height: 12),
              SizedBox(
                width: double.infinity,
                child: ElevatedButton(
                  style: ElevatedButton.styleFrom(
                    backgroundColor: PayNoraColors.brandSecondary,
                    foregroundColor: Colors.white,
                    padding: const EdgeInsets.symmetric(vertical: 14),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                  ),
                  onPressed: () => Navigator.pop(sheetCtx),
                  child: const Text('Close Receipt', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15)),
                ),
              ),
            ],
          ),
        ),
        );
      },
    );
  }

  Widget _receiptRow(String label, String value) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Text(label, style: const TextStyle(color: Colors.grey, fontSize: 13)),
        Text(value, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = ThemeNotifier.instance.isDarkMode;

    final firstName = (_profile?['first_name'] ?? '').toString().trim();

    return Scaffold(
      backgroundColor: theme.scaffoldBackgroundColor,
      appBar: AppBar(
        backgroundColor: isDark ? PayNoraColors.darkSurface : PayNoraColors.brandPrimary,
        elevation: 0,
        title: Row(
          children: [
            Image.asset('assets/logo.png', width: 32, height: 32, fit: BoxFit.contain, errorBuilder: (_, __, ___) => const Icon(Icons.bolt, color: PayNoraColors.brandSecondary)),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                firstName.isNotEmpty ? 'Hi $firstName' : 'Hi there',
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontWeight: FontWeight.w800, color: Colors.white, fontSize: 18, letterSpacing: -0.3),
              ),
            ),
          ],
        ),
        actions: [
          // Live Theme Toggle Button
          IconButton(
            icon: Icon(isDark ? Icons.light_mode_rounded : Icons.dark_mode_rounded, color: Colors.white),
            tooltip: 'Toggle Dark / Light Theme',
            onPressed: () {
              setState(() {
                ThemeNotifier.instance.toggleTheme();
              });
            },
          ),
          IconButton(
            icon: const Icon(Icons.refresh, color: Colors.white),
            onPressed: _loadDashboard,
          ),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator(color: PayNoraColors.brandSecondary))
          : RefreshIndicator(
              onRefresh: _loadDashboard,
              child: ListView(
                padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 16),
                children: [
                  // Total Net Worth Banner
                  Container(
                    padding: const EdgeInsets.all(22),
                    decoration: BoxDecoration(
                      gradient: LinearGradient(
                        colors: isDark
                            ? [const Color(0xFF131E3A), const Color(0xFF0F172A)]
                            : [PayNoraColors.brandPrimary, const Color(0xFF1E3A5F)],
                        begin: Alignment.topLeft,
                        end: Alignment.bottomRight,
                      ),
                      borderRadius: BorderRadius.circular(20),
                      boxShadow: [
                        BoxShadow(
                          color: PayNoraColors.brandPrimary.withOpacity(0.2),
                          blurRadius: 16,
                          offset: const Offset(0, 6),
                        ),
                      ],
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            const Text(
                              'TOTAL DOUBLE-CURRENCY BALANCE',
                              style: const TextStyle(color: Colors.white70, fontSize: 11, fontWeight: FontWeight.w700, letterSpacing: 0.5),
                            ),
                            IconButton(
                              constraints: const BoxConstraints(),
                              padding: EdgeInsets.zero,
                              icon: Icon(
                                _hideBalance ? Icons.visibility_off_rounded : Icons.visibility_rounded,
                                color: Colors.white70,
                                size: 18,
                              ),
                              onPressed: () => setState(() => _hideBalance = !_hideBalance),
                            ),
                          ],
                        ),
                        const SizedBox(height: 10),
                        Text(
                          _hideBalance
                              ? '••••••••••'
                              : (_wallets.isNotEmpty
                                  ? '${_wallets.first['currency']} ${_wallets.first['available_balance']}'
                                  : 'NGN 0.00'),
                          style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w900, color: Colors.white, letterSpacing: -0.5),
                        ),
                        const SizedBox(height: 6),
                        Row(
                          children: [
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                              decoration: BoxDecoration(
                                color: PayNoraColors.brandSecondary.withOpacity(0.2),
                                borderRadius: BorderRadius.circular(6),
                              ),
                              child: Text(
                                _wallets.length > 1
                                    ? 'Foreign Wallet: ${_wallets[1]['currency']} ${_hideBalance ? "••••" : _wallets[1]['available_balance']}'
                                    : 'Double-Currency Digital Wallets',
                                style: const TextStyle(color: PayNoraColors.brandSecondary, fontSize: 11, fontWeight: FontWeight.bold),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 12),
                        Container(
                          width: double.infinity,
                          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                          decoration: BoxDecoration(
                            color: Colors.white.withOpacity(0.08),
                            borderRadius: BorderRadius.circular(10),
                          ),
                          child: Wrap(
                            spacing: 12,
                            runSpacing: 6,
                            alignment: WrapAlignment.spaceBetween,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            children: [
                              GestureDetector(
                                onTap: () {
                                  final acc = '${_profile?['account_number'] ?? '9012345678'}';
                                  Clipboard.setData(ClipboardData(text: acc));
                                  ScaffoldMessenger.of(context).showSnackBar(
                                    SnackBar(content: Text('Account Number copied: $acc')),
                                  );
                                },
                                child: Row(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    const Icon(Icons.account_balance_wallet_outlined, color: Colors.white70, size: 14),
                                    const SizedBox(width: 5),
                                    Flexible(
                                      child: Text(
                                        (_profile?['virtual_account_assigned'] == true && (_profile?['bank_name'] ?? '').toString().isNotEmpty)
                                            ? '${_profile!['bank_name']}: ${_profile?['account_number']}'
                                            : 'Acc No: ${_profile?['account_number'] ?? '9012345678'}',
                                        overflow: TextOverflow.ellipsis,
                                        style: const TextStyle(color: Colors.white, fontSize: 11, fontWeight: FontWeight.w800),
                                      ),
                                    ),
                                    const SizedBox(width: 4),
                                    const Icon(Icons.copy, color: PayNoraColors.brandSecondary, size: 12),
                                  ],
                                ),
                              ),
                              GestureDetector(
                                onTap: () {
                                  final tag = '${_profile?['paynora_tag'] ?? '@paynora'}';
                                  Clipboard.setData(ClipboardData(text: tag));
                                  ScaffoldMessenger.of(context).showSnackBar(
                                    SnackBar(content: Text('MerryPay Tag copied: $tag')),
                                  );
                                },
                                child: Row(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    Text(
                                      'Tag: ${_profile?['paynora_tag'] ?? '@customer'}',
                                      style: const TextStyle(color: PayNoraColors.brandSecondary, fontSize: 11, fontWeight: FontWeight.w800),
                                    ),
                                    const SizedBox(width: 4),
                                    const Icon(Icons.copy, color: PayNoraColors.brandSecondary, size: 12),
                                  ],
                                ),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),

                  const SizedBox(height: 18),

                  // Quick Action Buttons Grid
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      _actionButton(
                        icon: Icons.send_rounded,
                        label: 'Send Abroad',
                        color: PayNoraColors.brandSecondary,
                        onTap: () => _pushAndRefresh(const SendScreen()),
                      ),
                      _actionButton(
                        icon: Icons.account_balance_rounded,
                        label: 'To Bank',
                        color: const Color(0xFF0EA5E9),
                        onTap: () => _pushAndRefresh(const LocalTransferScreen()),
                      ),
                      _actionButton(
                        icon: Icons.add_circle_outline,
                        label: 'Deposit',
                        color: isDark ? const Color(0xFF38BDF8) : PayNoraColors.brandPrimary,
                        onTap: () => _pushAndRefresh(const WalletsScreen()),
                      ),
                      _actionButton(
                        icon: Icons.swap_horiz_rounded,
                        label: 'Convert',
                        color: PayNoraColors.accentPurple,
                        onTap: () => _pushAndRefresh(const ExchangeScreen()),
                      ),
                    ],
                  ),
                  const SizedBox(height: 16),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      _actionButton(
                        icon: Icons.people_alt_outlined,
                        label: 'Recipients',
                        color: const Color(0xFFF59E0B),
                        onTap: () => _pushAndRefresh(const RecipientsScreen()),
                      ),
                      _actionButton(
                        icon: Icons.phone_in_talk_rounded,
                        label: 'Airtime',
                        color: const Color(0xFFEC4899),
                        onTap: () => _pushAndRefresh(const BillsScreen(initialTab: 0)),
                      ),
                      _actionButton(
                        icon: Icons.wifi_rounded,
                        label: 'Data',
                        color: const Color(0xFF14B8A6),
                        onTap: () => _pushAndRefresh(const BillsScreen(initialTab: 1)),
                      ),
                      _actionButton(
                        icon: Icons.grid_view_rounded,
                        label: 'More',
                        color: const Color(0xFF64748B),
                        onTap: () => _showMoreActionsSheet(context),
                      ),
                    ],
                  ),

                  const SizedBox(height: 24),

                  // Multi-Currency Wallets Carousel Header
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        'Active Wallets',
                        style: TextStyle(
                          fontSize: 17,
                          fontWeight: FontWeight.w800,
                          color: isDark ? PayNoraColors.darkTextPrimary : PayNoraColors.lightTextPrimary,
                        ),
                      ),
                      TextButton(
                        onPressed: () => _pushAndRefresh(const WalletsScreen()),
                        child: const Text('View All', style: TextStyle(color: PayNoraColors.brandSecondary, fontWeight: FontWeight.bold)),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),

                  // Horizontal Wallets List
                  SizedBox(
                    height: 120,
                    child: ListView.separated(
                      scrollDirection: Axis.horizontal,
                      itemCount: _wallets.length,
                      separatorBuilder: (_, __) => const SizedBox(width: 12),
                      itemBuilder: (context, index) {
                        final w = _wallets[index];
                        final curr = w['currency'] ?? 'USD';
                        final bal = w['available_balance'] ?? '0.00';
                        return Container(
                          width: 170,
                          padding: const EdgeInsets.all(16),
                          decoration: BoxDecoration(
                            color: isDark ? PayNoraColors.darkCard : Colors.white,
                            borderRadius: BorderRadius.circular(16),
                            border: Border.all(color: isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            mainAxisAlignment: MainAxisAlignment.spaceBetween,
                            children: [
                              Row(
                                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                children: [
                                  Text(
                                    curr,
                                    style: TextStyle(
                                      fontWeight: FontWeight.w800,
                                      fontSize: 15,
                                      color: isDark ? Colors.white : PayNoraColors.brandPrimary,
                                    ),
                                  ),
                                  Text(_getCurrencyFlag(curr), style: const TextStyle(fontSize: 18)),
                                ],
                              ),
                              Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  const Text('Available Balance', style: TextStyle(color: Colors.grey, fontSize: 10, fontWeight: FontWeight.w600)),
                                  const SizedBox(height: 2),
                                  Text(
                                    _hideBalance ? '••••' : '$bal $curr',
                                    style: TextStyle(
                                      fontWeight: FontWeight.w800,
                                      fontSize: 14,
                                      color: isDark ? Colors.white : PayNoraColors.lightTextPrimary,
                                    ),
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ],
                              ),
                            ],
                          ),
                        );
                      },
                    ),
                  ),

                  const SizedBox(height: 24),

                  // Live Corridors Rate Ticker
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        'Live Corridor FX Rates',
                        style: TextStyle(
                          fontSize: 17,
                          fontWeight: FontWeight.w800,
                          color: isDark ? PayNoraColors.darkTextPrimary : PayNoraColors.lightTextPrimary,
                        ),
                      ),
                      TextButton(
                        onPressed: () async {
                          await Navigator.push(context, MaterialPageRoute(builder: (_) => const ExchangeScreen()));
                          _loadDashboard();
                        },
                        child: const Text('Convert', style: TextStyle(color: PayNoraColors.brandSecondary, fontWeight: FontWeight.bold)),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),

                  SizedBox(
                    height: 90,
                    child: ListView.separated(
                      scrollDirection: Axis.horizontal,
                      itemCount: _corridors.length,
                      separatorBuilder: (_, __) => const SizedBox(width: 10),
                      itemBuilder: (context, i) {
                        final c = _corridors[i];
                        return Container(
                          width: 150,
                          padding: const EdgeInsets.all(12),
                          decoration: BoxDecoration(
                            color: isDark ? PayNoraColors.darkCard : Colors.white,
                            borderRadius: BorderRadius.circular(14),
                            border: Border.all(color: isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Text(c['flag']!, style: const TextStyle(fontSize: 11, fontWeight: FontWeight.bold)),
                              const SizedBox(height: 4),
                              Text(c['pair']!, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: Colors.grey)),
                              const SizedBox(height: 2),
                              Text(c['rate']!, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w800, color: PayNoraColors.brandSecondary)),
                            ],
                          ),
                        );
                      },
                    ),
                  ),

                  const SizedBox(height: 24),

                  // Recent Transactions Header
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        'Recent Transfers & Clearing',
                        style: TextStyle(
                          fontSize: 17,
                          fontWeight: FontWeight.w800,
                          color: isDark ? PayNoraColors.darkTextPrimary : PayNoraColors.lightTextPrimary,
                        ),
                      ),
                      TextButton(
                        onPressed: () => _pushAndRefresh(const TransactionsScreen()),
                        child: const Text('All Activity', style: TextStyle(color: PayNoraColors.brandSecondary, fontWeight: FontWeight.bold)),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),

                  // Recent Transactions List
                  if (_transfers.isEmpty)
                    Container(
                      padding: const EdgeInsets.symmetric(vertical: 28, horizontal: 18),
                      decoration: BoxDecoration(
                        color: isDark ? PayNoraColors.darkCard : Colors.white,
                        borderRadius: BorderRadius.circular(16),
                        border: Border.all(color: isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder),
                      ),
                      child: const Column(
                        children: [
                          Icon(Icons.receipt_long_outlined, color: Colors.grey, size: 32),
                          SizedBox(height: 8),
                          Text('No transfers or payments yet', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14)),
                          SizedBox(height: 4),
                          Text(
                            'Deposit funds into your Local or USD Wallet to send money, convert currencies, or pay utility bills.',
                            textAlign: TextAlign.center,
                            style: TextStyle(color: Colors.grey, fontSize: 12),
                          ),
                        ],
                      ),
                    )
                  else
                    ..._transfers.map((tx) {
                    final curr = tx['source_currency'] ?? 'NGN';
                    final amt = tx['source_amount'] ?? '0.00';
                    final recipient = tx['recipient_name'] ?? 'Recipient';
                    final id = tx['transfer_id'] ?? 'trf_001';
                    final stateStr = '${tx['state'] ?? 'COMPLETED'}'.toUpperCase();
                    final badge = _statusBadgeMeta(stateStr);
                    final isRefunded = stateStr == 'REFUNDED';
                    final isCredit = tx['direction'] == 'CREDIT' || isRefunded;

                    return Card(
                      color: isDark ? PayNoraColors.darkCard : Colors.white,
                      margin: const EdgeInsets.only(bottom: 10),
                      child: ListTile(
                        onTap: () => _showTransactionDetails(tx),
                        leading: CircleAvatar(
                          backgroundColor: isDark ? PayNoraColors.darkCardSubtle : PayNoraColors.lightCardSubtle,
                          child: Icon(
                            isRefunded ? Icons.replay_rounded : (isCredit ? Icons.arrow_downward_rounded : Icons.arrow_upward_rounded),
                            color: isRefunded ? PayNoraColors.accentPurple : PayNoraColors.brandSecondary,
                            size: 20,
                          ),
                        ),
                        title: Text(
                          recipient,
                          style: TextStyle(
                            fontWeight: FontWeight.w700,
                            fontSize: 15,
                            color: isDark ? Colors.white : PayNoraColors.lightTextPrimary,
                          ),
                        ),
                        subtitle: Text(
                          isRefunded ? '$id • Refunded to wallet' : '$id • ${badge['label']}',
                          style: const TextStyle(fontSize: 12, color: Colors.grey),
                        ),
                        trailing: Column(
                          mainAxisAlignment: MainAxisAlignment.center,
                          crossAxisAlignment: CrossAxisAlignment.end,
                          children: [
                            Text(
                              '${isCredit ? '+' : '-'}$amt $curr',
                              style: TextStyle(
                                fontWeight: FontWeight.w800,
                                fontSize: 14,
                                color: isRefunded ? PayNoraColors.accentPurple : (isDark ? Colors.white : PayNoraColors.lightTextPrimary),
                              ),
                            ),
                            const SizedBox(height: 2),
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                              decoration: BoxDecoration(
                                color: badge['bg'] as Color,
                                borderRadius: BorderRadius.circular(4),
                              ),
                              child: Text(
                                '${badge['label']}',
                                style: TextStyle(color: badge['fg'] as Color, fontSize: 9, fontWeight: FontWeight.bold),
                              ),
                            ),
                          ],
                        ),
                      ),
                    );
                  }).toList(),

                  const SizedBox(height: 30),
                ],
              ),
            ),
    );
  }

  void _showMoreActionsSheet(BuildContext context) {
    final isDark = ThemeNotifier.instance.isDarkMode;
    showModalBottomSheet(
      context: context,
      backgroundColor: isDark ? PayNoraColors.darkSurface : Colors.white,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      builder: (ctx) => Padding(
        padding: const EdgeInsets.fromLTRB(20, 14, 20, 28),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Center(
              child: Container(
                width: 40,
                height: 4,
                margin: const EdgeInsets.only(bottom: 16),
                decoration: BoxDecoration(
                  color: Colors.grey.withOpacity(0.35),
                  borderRadius: BorderRadius.circular(2),
                ),
              ),
            ),
            Text(
              'More Services',
              style: TextStyle(
                fontSize: 18,
                fontWeight: FontWeight.w900,
                color: isDark ? PayNoraColors.darkTextPrimary : PayNoraColors.lightTextPrimary,
              ),
            ),
            const SizedBox(height: 18),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceAround,
              children: [
                _actionButton(
                  icon: Icons.bolt_rounded,
                  label: 'Electricity',
                  color: const Color(0xFFEAB308),
                  onTap: () {
                    Navigator.pop(ctx);
                    _pushAndRefresh(const BillsScreen(initialTab: 2));
                  },
                ),
                _actionButton(
                  icon: Icons.live_tv_rounded,
                  label: 'Cable TV',
                  color: const Color(0xFF6366F1),
                  onTap: () {
                    Navigator.pop(ctx);
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(content: Text('Cable TV subscriptions are coming soon!')),
                    );
                  },
                ),
                _actionButton(
                  icon: Icons.school_rounded,
                  label: 'Education',
                  color: const Color(0xFF10B981),
                  onTap: () {
                    Navigator.pop(ctx);
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(content: Text('Education PINs (WAEC & JAMB) are coming soon!')),
                    );
                  },
                ),
                _actionButton(
                  icon: Icons.receipt_long_rounded,
                  label: 'All Bills',
                  color: PayNoraColors.brandSecondary,
                  onTap: () {
                    Navigator.pop(ctx);
                    _pushAndRefresh(const BillsScreen(initialTab: 0));
                  },
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _actionButton({
    required IconData icon,
    required String label,
    required Color color,
    required VoidCallback onTap,
  }) {
    final isDark = ThemeNotifier.instance.isDarkMode;
    return GestureDetector(
      onTap: onTap,
      child: Column(
        children: [
          Container(
            width: 58,
            height: 58,
            decoration: BoxDecoration(
              color: color.withOpacity(isDark ? 0.2 : 0.12),
              borderRadius: BorderRadius.circular(16),
              border: Border.all(color: color.withOpacity(0.3)),
            ),
            child: Icon(icon, color: color, size: 26),
          ),
          const SizedBox(height: 8),
          Text(
            label,
            style: TextStyle(
              fontSize: 12,
              fontWeight: FontWeight.w700,
              color: isDark ? PayNoraColors.darkTextPrimary : PayNoraColors.lightTextPrimary,
            ),
          ),
        ],
      ),
    );
  }

  String _getCurrencyFlag(String currency) {
    switch (currency) {
      case 'NGN': return '🇳🇬';
      case 'GBP': return '🇬🇧';
      case 'USD': return '🇺🇸';
      case 'EUR': return '🇪🇺';
      case 'CAD': return '🇨🇦';
      case 'AED': return '🇦🇪';
      case 'GHS': return '🇬🇭';
      case 'ZAR': return '🇿🇦';
      default: return '🌐';
    }
  }
}
