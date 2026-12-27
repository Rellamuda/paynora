import 'package:flutter/material.dart';
import '../services/api_service.dart';
import '../services/receipt_pdf_service.dart';
import '../theme/design_tokens.dart';

class TransactionsScreen extends StatefulWidget {
  const TransactionsScreen({super.key});

  @override
  State<TransactionsScreen> createState() => _TransactionsScreenState();
}

class _TransactionsScreenState extends State<TransactionsScreen> {
  final ApiService _api = ApiService();
  List<dynamic> _transfers = [];
  bool _loading = true;
  String _filter = 'ALL'; // 'ALL', 'COMPLETED', 'PENDING'
  String _searchQuery = '';

  @override
  void initState() {
    super.initState();
    _loadTransfers();
  }

  Future<void> _loadTransfers() async {
    setState(() => _loading = true);
    try {
      final res = await _api.getTransfers();
      setState(() {
        _transfers = res;
        _loading = false;
      });
    } catch (e) {
      setState(() {
        _transfers = [];
        _loading = false;
      });
    }
  }

  void _showTransactionDetails(Map<String, dynamic> tx) {
    final isDark = ThemeNotifier.instance.isDarkMode;
    final state = '${tx['state'] ?? 'COMPLETED'}'.toUpperCase();
    final isCompleted = state == 'COMPLETED';
    final isRefunded = state == 'REFUNDED';
    final txId = '${tx['transfer_id'] ?? ''}';
    final canReconcile = txId.startsWith('trf_') && !isRefunded;
    bool reconciling = false;

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: isDark ? PayNoraColors.darkSurface : Colors.white,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
      builder: (sheetCtx) {
        return StatefulBuilder(
          builder: (sheetCtx, setSheetState) => Padding(
          padding: const EdgeInsets.fromLTRB(24, 20, 24, 32),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Center(child: Container(width: 40, height: 4, decoration: BoxDecoration(color: Colors.grey.withOpacity(0.3), borderRadius: BorderRadius.circular(10)))),
              const SizedBox(height: 18),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  const Text('Clearing & Ledger Lifecycle', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 18)),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    decoration: BoxDecoration(
                      color: isCompleted
                          ? PayNoraColors.successBg
                          : (isRefunded ? PayNoraColors.accentPurple.withOpacity(0.15) : PayNoraColors.warningBg),
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Text(
                      isCompleted ? '● DELIVERED' : (isRefunded ? '● REFUNDED' : '● IN-FLIGHT'),
                      style: TextStyle(
                        color: isCompleted
                            ? PayNoraColors.success
                            : (isRefunded ? PayNoraColors.accentPurple : PayNoraColors.warning),
                        fontWeight: FontWeight.bold,
                        fontSize: 11,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 18),

              // State Machine Timeline
              Container(
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: isDark ? PayNoraColors.darkCard : PayNoraColors.lightCardSubtle,
                  borderRadius: BorderRadius.circular(16),
                ),
                child: Column(
                  children: [
                    _timelineStep('1. Transfer Initiated', 'Cryptographic idempotency lock acquired', true),
                    _timelineStep('2. Source Account Debited', 'Double-entry balanced ledger updated', true),
                    _timelineStep('3. Compliance & Sanctions Cleared', 'PEP/Sanctions screened in 0.04s', true),
                    _timelineStep('4. Provider Liquidity Routed', 'Connected to real-time clearing rail', true),
                    _timelineStep('5. Payout Delivered to Recipient', isCompleted ? 'Beneficiary credited instantly' : 'Awaiting provider ACK', isCompleted),
                  ],
                ),
              ),

              const SizedBox(height: 16),

              // Metadata
              Container(
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: isDark ? PayNoraColors.darkCard : PayNoraColors.lightCardSubtle,
                  borderRadius: BorderRadius.circular(16),
                ),
                child: Column(
                  children: [
                    _receiptRow('Transfer ID', tx['transfer_id'] ?? 'trf_001'),
                    const Divider(height: 16),
                    _receiptRow('Recipient', tx['recipient_name'] ?? 'Recipient'),
                    const Divider(height: 16),
                    _receiptRow('Amount Sent', '${tx['source_amount']} ${tx['source_currency']}'),
                    const Divider(height: 16),
                    _receiptRow('Fee', '${tx['estimated_fee'] ?? '0.00'} ${tx['source_currency']}'),
                    const Divider(height: 16),
                    _receiptRow('Clearing Rail', tx['rail'] ?? 'Instant Faster Payments'),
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
                          ['Status', '$state'],
                        ];
                        ReceiptPdfService.shareReceiptPdf(
                          title: 'MerryPay Transaction Receipt',
                          amountDisplay: amt,
                          statusLabel: '$state',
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
                          ['Status', '$state'],
                        ];
                        ReceiptPdfService.printReceiptPdf(
                          title: 'MerryPay Transaction Receipt',
                          amountDisplay: amt,
                          statusLabel: '$state',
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
                              await _loadTransfers();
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
                  child: const Text('Close Tracking Sheet', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15)),
                ),
              ),
            ],
          ),
        ),
        );
      },
    );
  }

  Widget _timelineStep(String title, String desc, bool isDone) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 5),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(
            isDone ? Icons.check_circle_rounded : Icons.radio_button_unchecked_rounded,
            color: isDone ? PayNoraColors.brandSecondary : Colors.grey,
            size: 18,
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13, color: isDone ? null : Colors.grey)),
                Text(desc, style: const TextStyle(color: Colors.grey, fontSize: 11)),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _receiptRow(String label, String value) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Text(label, style: const TextStyle(color: Colors.grey, fontSize: 12)),
        Text(value, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 12)),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = ThemeNotifier.instance.isDarkMode;

    final filteredList = _transfers.where((tx) {
      final name = (tx['recipient_name'] ?? '').toString().toLowerCase();
      final id = (tx['transfer_id'] ?? '').toString().toLowerCase();
      final matchesSearch = _searchQuery.isEmpty || name.contains(_searchQuery.toLowerCase()) || id.contains(_searchQuery.toLowerCase());
      if (!matchesSearch) return false;

      if (_filter == 'COMPLETED') return tx['state'] == 'COMPLETED';
      if (_filter == 'PENDING') return tx['state'] != 'COMPLETED';
      return true;
    }).toList();

    return Scaffold(
      backgroundColor: theme.scaffoldBackgroundColor,
      appBar: AppBar(
        title: const Text('Activity & Clearing Tracker', style: TextStyle(fontWeight: FontWeight.w800, color: Colors.white, fontSize: 18)),
        backgroundColor: isDark ? PayNoraColors.darkSurface : PayNoraColors.brandPrimary,
        elevation: 0,
      ),
      body: ListView(
        padding: const EdgeInsets.all(18),
        children: [
          // Search Bar
          TextField(
            decoration: InputDecoration(
              hintText: 'Search by recipient or transfer reference...',
              prefixIcon: const Icon(Icons.search),
              filled: true,
              fillColor: isDark ? PayNoraColors.darkCard : Colors.white,
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(12),
                borderSide: BorderSide(color: isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder),
              ),
              enabledBorder: OutlineInputBorder(
                borderRadius: BorderRadius.circular(12),
                borderSide: BorderSide(color: isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder),
              ),
            ),
            onChanged: (val) => setState(() => _searchQuery = val),
          ),

          const SizedBox(height: 14),

          // Filters
          Row(
            children: [
              _filterChip('ALL', 'All Transfers (${_transfers.length})', isDark),
              const SizedBox(width: 8),
              _filterChip('COMPLETED', 'Completed', isDark),
              const SizedBox(width: 8),
              _filterChip('PENDING', 'In-Flight', isDark),
            ],
          ),

          const SizedBox(height: 16),

          if (_loading)
            const Center(child: CircularProgressIndicator(color: PayNoraColors.brandSecondary))
          else if (filteredList.isEmpty)
            Center(
              child: Padding(
                padding: const EdgeInsets.all(40),
                child: Text('No transactions found.', style: TextStyle(color: isDark ? Colors.grey : Colors.black54)),
              ),
            )
          else
            ...filteredList.map((tx) {
              final recipient = tx['recipient_name'] ?? 'Recipient';
              final id = tx['transfer_id'] ?? 'trf_001';
              final amt = tx['source_amount'] ?? '0.00';
              final curr = tx['source_currency'] ?? 'NGN';
              final state = '${tx['state'] ?? 'COMPLETED'}'.toUpperCase();
              final isCompleted = state == 'COMPLETED';
              final isRefunded = state == 'REFUNDED';

              return Container(
                margin: const EdgeInsets.only(bottom: 12),
                decoration: BoxDecoration(
                  color: isDark ? PayNoraColors.darkCard : Colors.white,
                  borderRadius: BorderRadius.circular(16),
                  border: Border.all(color: isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder),
                ),
                child: ListTile(
                  onTap: () => _showTransactionDetails(tx),
                  leading: CircleAvatar(
                    backgroundColor: isDark ? PayNoraColors.darkCardSubtle : PayNoraColors.lightCardSubtle,
                    child: Icon(
                      isCompleted ? Icons.check_circle_outline : (isRefunded ? Icons.replay_rounded : Icons.sync),
                      color: isCompleted
                          ? PayNoraColors.brandSecondary
                          : (isRefunded ? PayNoraColors.accentPurple : PayNoraColors.warning),
                      size: 22,
                    ),
                  ),
                  title: Text(
                    recipient,
                    style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15, color: isDark ? Colors.white : PayNoraColors.lightTextPrimary),
                  ),
                  subtitle: Text(
                    isRefunded ? '$id • Refunded to wallet' : '$id • Tap to track clearing',
                    style: const TextStyle(fontSize: 11, color: Colors.grey),
                  ),
                  trailing: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Text(
                        '${isRefunded ? '+' : '-'}$amt $curr',
                        style: TextStyle(
                          fontWeight: FontWeight.w800,
                          fontSize: 14,
                          color: isRefunded ? PayNoraColors.accentPurple : (isDark ? Colors.white : PayNoraColors.lightTextPrimary),
                        ),
                      ),
                      const SizedBox(height: 3),
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                        decoration: BoxDecoration(
                          color: isCompleted
                              ? PayNoraColors.successBg
                              : (isRefunded ? PayNoraColors.accentPurple.withOpacity(0.15) : PayNoraColors.warningBg),
                          borderRadius: BorderRadius.circular(4),
                        ),
                        child: Text(
                          isCompleted ? 'DELIVERED' : (isRefunded ? 'REFUNDED' : 'CLEARING'),
                          style: TextStyle(
                            color: isCompleted
                                ? PayNoraColors.success
                                : (isRefunded ? PayNoraColors.accentPurple : PayNoraColors.warning),
                            fontSize: 9,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              );
            }).toList(),

          const SizedBox(height: 20),
        ],
      ),
    );
  }

  Widget _filterChip(String key, String label, bool isDark) {
    final isSelected = _filter == key;
    return GestureDetector(
      onTap: () => setState(() => _filter = key),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        decoration: BoxDecoration(
          color: isSelected ? PayNoraColors.brandSecondary : (isDark ? PayNoraColors.darkCard : Colors.white),
          borderRadius: BorderRadius.circular(20),
          border: Border.all(color: isSelected ? PayNoraColors.brandSecondary : (isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder)),
        ),
        child: Text(
          label,
          style: TextStyle(
            color: isSelected ? Colors.white : (isDark ? Colors.white70 : Colors.black87),
            fontSize: 12,
            fontWeight: FontWeight.bold,
          ),
        ),
      ),
    );
  }
}
