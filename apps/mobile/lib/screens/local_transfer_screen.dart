import 'dart:async';
import 'package:flutter/material.dart';
import '../services/api_service.dart';
import '../services/receipt_pdf_service.dart';
import '../theme/design_tokens.dart';

/// Local Bank Transfer: Local Currency Wallet -> local commercial bank in the same country.
/// Includes Alphabetical Searchable Bank Picker & auto-populated Recipient Legal Full Name box.
class LocalTransferScreen extends StatefulWidget {
  const LocalTransferScreen({super.key});

  @override
  State<LocalTransferScreen> createState() => _LocalTransferScreenState();
}

class _LocalTransferScreenState extends State<LocalTransferScreen> {
  final ApiService _api = ApiService();
  final TextEditingController _accountCtrl = TextEditingController();
  final TextEditingController _recipientNameCtrl = TextEditingController();
  final TextEditingController _amountCtrl = TextEditingController();
  final TextEditingController _narrationCtrl = TextEditingController();

  static const Map<String, Map<String, String>> _countryMeta = {
    'NGN': {'country': 'NG', 'symbol': '₦', 'flag': '🇳🇬'},
    'GHS': {'country': 'GH', 'symbol': 'GH₵', 'flag': '🇬🇭'},
    'KES': {'country': 'KE', 'symbol': 'KSh', 'flag': '🇰🇪'},
    'ZAR': {'country': 'ZA', 'symbol': 'R', 'flag': '🇿🇦'},
    'GBP': {'country': 'GB', 'symbol': '£', 'flag': '🇬🇧'},
    'CAD': {'country': 'CA', 'symbol': 'CA\$', 'flag': '🇨🇦'},
    'USD': {'country': 'US', 'symbol': '\$', 'flag': '🇺🇸'},
    'EUR': {'country': 'DE', 'symbol': '€', 'flag': '🇪🇺'},
    'AED': {'country': 'AE', 'symbol': 'AED ', 'flag': '🇦🇪'},
  };

  String _currency = 'NGN';
  String _balance = '0.00';
  List<Map<String, dynamic>> _banks = [];
  Map<String, dynamic>? _selectedBank;
  List<Map<String, dynamic>> _bankMatches = [];
  bool _loadingBanks = true;
  bool _resolving = false;
  String? _resolvedName;
  String? _resolveError;
  bool _sending = false;
  Map<String, dynamic>? _success;
  Timer? _debounce;

  String get _symbol => _countryMeta[_currency]?['symbol'] ?? '$_currency ';
  String get _country => _countryMeta[_currency]?['country'] ?? 'NG';
  int get _minAccLen => _country == 'NG' ? 10 : 7;

  double _transferFee(double amount) {
    if (amount <= 0) return 0.0;
    if (_currency.toUpperCase() == 'NGN') {
      if (amount <= 5000) return 25.0;
      if (amount <= 50000) return 35.0;
      return 65.0;
    }
    final pct = amount * 0.005;
    if (pct < 1.0) return 1.0;
    if (pct > 50.0) return 50.0;
    return double.parse(pct.toStringAsFixed(2));
  }

  @override
  void initState() {
    super.initState();
    _loadWalletAndBanks();
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _accountCtrl.dispose();
    _recipientNameCtrl.dispose();
    _amountCtrl.dispose();
    _narrationCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadWalletAndBanks() async {
    try {
      final wallets = await _api.getWallets();
      final local = wallets.firstWhere(
        (w) => w['is_local'] == true || (w['currency'] != null && w['currency'] != 'USD'),
        orElse: () => wallets.isNotEmpty ? wallets.first : null,
      );
      if (local != null) {
        _currency = local['currency'];
        _balance = '${local['available_balance'] ?? '0.00'}';
      }
    } catch (_) {
      _balance = '0.00';
    }
    await _loadBanks();
  }

  Future<void> _loadBanks() async {
    setState(() => _loadingBanks = true);
    try {
      final raw = await _api.getSupportedBanks(_country);
      final parsed = raw.map((b) => Map<String, dynamic>.from(b as Map)).toList();
      parsed.sort((a, b) => '${a['name']}'.toLowerCase().compareTo('${b['name']}'.toLowerCase()));
      setState(() {
        _banks = parsed;
        _loadingBanks = false;
      });
    } catch (_) {
      final fallback = [
        {'code': '044', 'name': 'Access Bank'},
        {'code': '023', 'name': 'Citibank Nigeria'},
        {'code': '050', 'name': 'Ecobank Nigeria'},
        {'code': '070', 'name': 'Fidelity Bank'},
        {'code': '011', 'name': 'First Bank of Nigeria'},
        {'code': '214', 'name': 'First City Monument Bank (FCMB)'},
        {'code': '058', 'name': 'Guaranty Trust Bank (GTBank)'},
        {'code': '50211', 'name': 'Kuda Bank'},
        {'code': '50515', 'name': 'Moniepoint MFB'},
        {'code': '999992', 'name': 'OPay Digital Services'},
        {'code': '999991', 'name': 'PalmPay'},
        {'code': '221', 'name': 'Stanbic IBTC Bank'},
        {'code': '033', 'name': 'United Bank for Africa (UBA)'},
        {'code': '035', 'name': 'Wema Bank'},
        {'code': '057', 'name': 'Zenith Bank'},
      ];
      fallback.sort((a, b) => '${a['name']}'.toLowerCase().compareTo('${b['name']}'.toLowerCase()));
      setState(() {
        _banks = fallback;
        _loadingBanks = false;
      });
    }
  }

  Future<void> _openSearchableBankPicker(bool isDark) async {
    final searchCtrl = TextEditingController();
    final picked = await showModalBottomSheet<Map<String, dynamic>>(
      context: context,
      isScrollControlled: true,
      backgroundColor: isDark ? PayNoraColors.darkSurface : Colors.white,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setModalState) {
          final q = searchCtrl.text.trim().toLowerCase();
          final filtered = _banks.where((b) {
            return '${b['name']}'.toLowerCase().contains(q) || '${b['code']}'.toLowerCase().contains(q);
          }).toList();
          return DraggableScrollableSheet(
            expand: false,
            initialChildSize: 0.75,
            maxChildSize: 0.9,
            minChildSize: 0.5,
            builder: (_, scrollCtrl) => Padding(
              padding: const EdgeInsets.fromLTRB(20, 16, 20, 16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('Select Recipient Bank ($_country · A–Z)',
                      style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w900)),
                  const SizedBox(height: 12),
                  TextField(
                    controller: searchCtrl,
                    autofocus: true,
                    onChanged: (_) => setModalState(() {}),
                    decoration: InputDecoration(
                      hintText: 'Search bank name...',
                      prefixIcon: const Icon(Icons.search),
                      border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
                    ),
                  ),
                  const SizedBox(height: 12),
                  Expanded(
                    child: filtered.isEmpty
                        ? const Center(child: Text('No matching banks found.'))
                        : ListView.separated(
                            controller: scrollCtrl,
                            itemCount: filtered.length,
                            separatorBuilder: (_, __) => const Divider(height: 1),
                            itemBuilder: (_, i) {
                              final b = filtered[i];
                              final selected = '${b['code']}' == '${_selectedBank?['code']}';
                              return ListTile(
                                leading: const Icon(Icons.account_balance, color: PayNoraColors.brandSecondary),
                                title: Text('${b['name']}', style: const TextStyle(fontWeight: FontWeight.w700)),
                                trailing: selected
                                    ? const Icon(Icons.check_circle, color: PayNoraColors.brandSecondary)
                                    : null,
                                onTap: () => Navigator.pop(ctx, b),
                              );
                            },
                          ),
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );

    if (picked != null) {
      setState(() {
        _selectedBank = picked;
        _resolvedName = null;
      });
      if (_accountCtrl.text.trim().length >= _minAccLen) {
        _resolveAccount(overrideBankCode: '${picked['code']}');
      }
    }
  }

  void _onAccountChanged(String value) {
    String cleaned = value.trim().replaceAll(RegExp(r'[\s\-]'), '');
    // Auto-normalize 11-digit Nigerian phone numbers (e.g. 08031234567 -> 8031234567) for OPay / PalmPay / Moniepoint
    if (_country == 'NG' && cleaned.length == 11 && RegExp(r'^0(70|80|81|90|91)\d{8}$').hasMatch(cleaned)) {
      cleaned = cleaned.substring(1);
      _accountCtrl.value = TextEditingValue(
        text: cleaned,
        selection: TextSelection.collapsed(offset: cleaned.length),
      );
    }
    setState(() {
      _resolvedName = null;
      _resolveError = null;
      _selectedBank = null;
      _bankMatches = [];
      _recipientNameCtrl.clear();
    });
    _debounce?.cancel();
    if (cleaned.length >= _minAccLen) {
      _debounce = Timer(const Duration(milliseconds: 350), () => _resolveAccount());
    }
  }

  Future<void> _resolveAccount({String? overrideBankCode}) async {
    String acc = _accountCtrl.text.trim().replaceAll(RegExp(r'[\s\-]'), '');
    if (_country == 'NG' && acc.length == 11 && RegExp(r'^0(70|80|81|90|91)\d{8}$').hasMatch(acc)) {
      acc = acc.substring(1);
      _accountCtrl.text = acc;
    }
    if (acc.length < _minAccLen) return;
    setState(() {
      _resolving = true;
      _resolveError = null;
    });
    try {
      final res = await _api.resolveBankAccount(
        accountNumber: acc,
        bankCode: overrideBankCode,
        currency: _currency,
        country: _country,
      );
      final name = res['account_name']?.toString();
      final bankCode = res['bank_code']?.toString();
      final bankName = res['bank_name']?.toString();
      final rawMatches = res['matches'];
      final parsedMatches = rawMatches is List
          ? rawMatches.map((m) => Map<String, dynamic>.from(m as Map)).toList()
          : <Map<String, dynamic>>[];

      Map<String, dynamic>? detectedBank = _selectedBank;
      if (bankCode != null && bankCode.isNotEmpty) {
        detectedBank = _banks.firstWhere(
          (b) => '${b['code']}' == bankCode,
          orElse: () => {'code': bankCode, 'name': (bankName != null && bankName.isNotEmpty) ? bankName : bankCode},
        );
      }

      if (name != null && name.isNotEmpty) {
        setState(() {
          _selectedBank = detectedBank;
          _bankMatches = parsedMatches;
          _resolvedName = name;
          _recipientNameCtrl.text = name;
          _resolving = false;
        });
        return;
      }
      setState(() {
        _resolving = false;
        _resolveError = 'Could not verify this account number. Please check the number and select the recipient bank.';
      });
    } catch (e) {
      String errMsg = 'Could not verify account number right now. Please check the number or select bank manually.';
      try {
        final detail = (e as dynamic).response?.data?['detail'];
        if (detail != null) errMsg = '$detail';
      } catch (_) {}
      setState(() {
        _resolving = false;
        _resolveError = errMsg;
      });
    }
  }

  Future<void> _confirmAndSend() async {
    final amount = double.tryParse(_amountCtrl.text.replaceAll(',', '')) ?? 0;
    final fee = _transferFee(amount);
    final totalDebit = amount + fee;
    final bal = double.tryParse(_balance) ?? 0;
    final recipientName = _recipientNameCtrl.text.trim().isNotEmpty
        ? _recipientNameCtrl.text.trim()
        : (_resolvedName ?? '');
    if (_selectedBank == null) {
      _snack('Please select the recipient bank.');
      return;
    }
    if (recipientName.isEmpty) {
      _snack('Please verify the recipient account first.');
      return;
    }
    if (amount <= 0) {
      _snack('Enter a valid amount.');
      return;
    }
    if (totalDebit > bal) {
      _snack('Insufficient $_currency balance. Transfer + fee requires $_symbol${totalDebit.toStringAsFixed(2)}.');
      return;
    }

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Confirm Transfer'),
        content: Text(
          'Send $_symbol${amount.toStringAsFixed(2)} to\n$recipientName\n${_selectedBank!['name']} • ${_accountCtrl.text}\n\nTransfer Fee: $_symbol${fee.toStringAsFixed(2)}\nTotal Wallet Debit: $_symbol${totalDebit.toStringAsFixed(2)}',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Confirm')),
        ],
      ),
    );
    if (ok != true) return;

    setState(() => _sending = true);
    final payload = {
      'source_currency': _currency,
      'destination_currency': _currency,
      'source_amount': amount.toStringAsFixed(2),
      'recipient_name': recipientName,
      'source_country': _country,
      'destination_country': _country,
      'recipient_currency_mode': 'LOCAL_CURRENCY',
      'payout_method': 'LOCAL_BANK',
      'narration': _narrationCtrl.text,
      'account_details': {
        'account_number': _accountCtrl.text.trim(),
        'bank_code': '${_selectedBank!['code']}',
        'institution': _selectedBank!['name'],
      },
    };
    try {
      final res = await _api.createTransfer(payload, 'mob_loc_${DateTime.now().millisecondsSinceEpoch}');
      if (res['wallet_balance_after'] != null) {
        _balance = '${res['wallet_balance_after']}';
      }
      setState(() {
        _success = res;
        _sending = false;
      });
    } catch (e) {
      setState(() => _sending = false);
      String msg = 'Transfer failed. Please try again.';
      try {
        final detail = (e as dynamic).response?.data?['detail'];
        if (detail != null) msg = '$detail';
      } catch (_) {}
      _snack(msg);
    }
  }

  void _snack(String msg) =>
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));

  @override
  Widget build(BuildContext context) {
    final isDark = ThemeNotifier.instance.isDarkMode;
    final card = isDark ? PayNoraColors.darkCard : Colors.white;
    final border = isDark ? PayNoraColors.darkBorder : PayNoraColors.lightBorder;

    if (_success != null) return _buildSuccess(isDark);

    return Scaffold(
      backgroundColor: Theme.of(context).scaffoldBackgroundColor,
      appBar: AppBar(
        title: const Text('Local Bank Transfer',
            style: TextStyle(fontWeight: FontWeight.w800, fontSize: 18, color: Colors.white)),
        backgroundColor: isDark ? PayNoraColors.darkSurface : PayNoraColors.brandPrimary,
        iconTheme: const IconThemeData(color: Colors.white),
        elevation: 0,
      ),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          // Source wallet
          Container(
            padding: const EdgeInsets.all(18),
            decoration: BoxDecoration(
              gradient: const LinearGradient(colors: [PayNoraColors.brandPrimary, Color(0xFF1B3A5C)]),
              borderRadius: BorderRadius.circular(18),
            ),
            child: Row(
              children: [
                Text(_countryMeta[_currency]?['flag'] ?? '🌐', style: const TextStyle(fontSize: 30)),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('FROM $_currency WALLET',
                          style: const TextStyle(color: Colors.white70, fontSize: 11, fontWeight: FontWeight.bold)),
                      const SizedBox(height: 4),
                      Text('$_symbol$_balance',
                          style: const TextStyle(color: Colors.white, fontSize: 22, fontWeight: FontWeight.w900)),
                    ],
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                  decoration: BoxDecoration(
                    color: PayNoraColors.brandSecondary.withOpacity(0.2),
                    borderRadius: BorderRadius.circular(20),
                  ),
                  child: Text(_currency == 'NGN' ? '₦25–₦65 NIP fee' : '0.5% Bank fee',
                      style: const TextStyle(color: PayNoraColors.brandSecondary, fontSize: 11, fontWeight: FontWeight.bold)),
                ),
              ],
            ),
          ),
          const SizedBox(height: 20),

          Container(
            padding: const EdgeInsets.all(18),
            decoration: BoxDecoration(
              color: card,
              borderRadius: BorderRadius.circular(18),
              border: Border.all(color: border),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                _label('ACCOUNT NUMBER'),
                TextField(
                  controller: _accountCtrl,
                  keyboardType: TextInputType.number,
                  maxLength: _country == 'NG' ? 11 : 20,
                  onChanged: _onAccountChanged,
                  style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700, letterSpacing: 2),
                  decoration: InputDecoration(
                    hintText: _country == 'NG' ? 'Enter 10-digit account no. (OPay: omit leading 0)' : 'Enter account number',
                    helperText: 'Bank & full name are detected automatically',
                    counterText: '',
                    suffixIcon: _resolving
                        ? const Padding(
                            padding: EdgeInsets.all(12),
                            child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                          )
                        : IconButton(
                            icon: const Icon(Icons.verified_outlined, color: PayNoraColors.brandSecondary),
                            onPressed: () => _resolveAccount(overrideBankCode: _selectedBank?['code']?.toString()),
                          ),
                  ),
                ),
                const SizedBox(height: 16),
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    _label('RECIPIENT BANK'),
                    if (_banks.isNotEmpty)
                      GestureDetector(
                        onTap: () => _openSearchableBankPicker(isDark),
                        child: Text(
                          _selectedBank != null ? 'Change bank' : 'Select manually',
                          style: const TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w700,
                            color: PayNoraColors.brandSecondary,
                          ),
                        ),
                      ),
                  ],
                ),
                _loadingBanks
                    ? const Padding(
                        padding: EdgeInsets.all(12),
                        child: LinearProgressIndicator(),
                      )
                    : Container(
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
                        decoration: BoxDecoration(
                          color: _selectedBank != null
                              ? PayNoraColors.brandSecondary.withOpacity(0.06)
                              : null,
                          border: Border.all(
                            color: _selectedBank != null ? PayNoraColors.brandSecondary : border,
                          ),
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: Row(
                          children: [
                            Icon(
                              Icons.account_balance,
                              size: 20,
                              color: _selectedBank != null ? PayNoraColors.brandSecondary : Colors.grey,
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Text(
                                _resolving
                                    ? 'Detecting recipient bank...'
                                    : (_selectedBank != null
                                        ? '${_selectedBank!['name']}'
                                        : 'Auto-detected when account number is entered'),
                                style: TextStyle(
                                  fontWeight: _selectedBank != null ? FontWeight.w700 : FontWeight.normal,
                                  color: _selectedBank != null ? null : Colors.grey,
                                ),
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            if (_selectedBank != null)
                              const Icon(Icons.check_circle, size: 18, color: PayNoraColors.success),
                          ],
                        ),
                      ),
                if (_bankMatches.length > 1) ...[
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 8,
                    runSpacing: 6,
                    children: _bankMatches.map((m) {
                      final isSelected = '${m['bank_code']}' == '${_selectedBank?['code']}';
                      return ChoiceChip(
                        label: Text('${m['bank_name']}'),
                        selected: isSelected,
                        onSelected: (_) {
                          setState(() {
                            _selectedBank = {'code': m['bank_code'], 'name': m['bank_name']};
                            _resolvedName = '${m['account_name']}';
                            _recipientNameCtrl.text = '${m['account_name']}';
                          });
                        },
                      );
                    }).toList(),
                  ),
                ],
                const SizedBox(height: 16),
                _label('RECIPIENT LEGAL FULL NAME'),
                TextField(
                  controller: _recipientNameCtrl,
                  decoration: InputDecoration(
                    hintText: 'Auto-populated when account number is verified',
                    prefixIcon: _resolvedName != null
                        ? const Icon(Icons.verified, color: PayNoraColors.success)
                        : const Icon(Icons.person_outline),
                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
                  ),
                ),
                if (_resolveError != null) ...[
                  const SizedBox(height: 6),
                  Text(_resolveError!, style: const TextStyle(color: PayNoraColors.error, fontSize: 12)),
                ],
              ],
            ),
          ),
          const SizedBox(height: 20),

          Container(
            padding: const EdgeInsets.all(18),
            decoration: BoxDecoration(
              color: card,
              borderRadius: BorderRadius.circular(18),
              border: Border.all(color: border),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                _label('AMOUNT ($_currency)'),
                TextField(
                  controller: _amountCtrl,
                  keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w900),
                  decoration: InputDecoration(prefixText: '$_symbol ', hintText: '0.00'),
                ),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: ['2000', '5000', '10000', '50000', '100000']
                      .map((a) => ActionChip(
                            label: Text('$_symbol$a'),
                            onPressed: () => setState(() => _amountCtrl.text = a),
                          ))
                      .toList(),
                ),
                const SizedBox(height: 18),
                _label('NARRATION (OPTIONAL)'),
                TextField(
                  controller: _narrationCtrl,
                  maxLength: 60,
                  decoration: const InputDecoration(hintText: 'e.g. Rent, School fees'),
                ),
              ],
            ),
          ),
          const SizedBox(height: 24),

          SizedBox(
            height: 56,
            child: ElevatedButton.icon(
              onPressed: _sending ? null : _confirmAndSend,
              icon: _sending
                  ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                  : const Icon(Icons.fingerprint, color: Colors.white),
              label: Text(
                _recipientNameCtrl.text.isEmpty
                    ? 'Transfer'
                    : 'Transfer $_symbol${_amountCtrl.text.isEmpty ? '0' : _amountCtrl.text} to ${_recipientNameCtrl.text.split(' ').first}',
                style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w800, fontSize: 16),
              ),
              style: ElevatedButton.styleFrom(
                backgroundColor: PayNoraColors.brandSecondary,
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _label(String text) => Padding(
        padding: const EdgeInsets.only(bottom: 6),
        child: Text(text, style: const TextStyle(color: Colors.grey, fontSize: 11, fontWeight: FontWeight.bold)),
      );

  Widget _buildSuccess(bool isDark) {
    final txState = '${_success?['state'] ?? 'COMPLETED'}'.toUpperCase();
    final isDelivered = txState == 'COMPLETED';
    return Scaffold(
      backgroundColor: Theme.of(context).scaffoldBackgroundColor,
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(28),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(
                isDelivered ? Icons.check_circle : Icons.schedule_send_rounded,
                color: isDelivered ? PayNoraColors.success : PayNoraColors.warning,
                size: 90,
              ),
              const SizedBox(height: 20),
              Text(
                isDelivered ? 'Transfer Sent' : 'Transfer Processing (NIP)',
                style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w900),
              ),
              const SizedBox(height: 10),
              Text(
                '$_symbol${_amountCtrl.text} sent to ${_recipientNameCtrl.text}\n${_selectedBank?['name']} • ${_accountCtrl.text}',
                textAlign: TextAlign.center,
                style: const TextStyle(color: Colors.grey, height: 1.5),
              ),
              const SizedBox(height: 10),
              Text('Fee: $_symbol${_success?['estimated_fee'] ?? '0.00'} · Ref: ${_success?['transfer_id'] ?? ''}',
                  style: const TextStyle(fontSize: 12, color: Colors.grey)),
              const SizedBox(height: 24),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: () {
                        final ref = '${_success?['transfer_id'] ?? 'SM_TRF'}';
                        final amt = '$_symbol${_success?['source_amount'] ?? _amountCtrl.text}';
                        final rows = <List<String>>[
                          ['Reference', ref],
                          ['Recipient', _recipientNameCtrl.text],
                          ['Bank', '${_selectedBank?['name'] ?? ''}'],
                          ['Account Number', _accountCtrl.text.trim()],
                          ['Amount Sent', amt],
                          ['Transfer Fee', '$_symbol${_success?['estimated_fee'] ?? '0.00'}'],
                          ['Status', '${_success?['state'] ?? 'COMPLETED'}'],
                        ];
                        ReceiptPdfService.shareReceiptPdf(
                          title: 'MerryPay Bank Transfer Receipt',
                          amountDisplay: amt,
                          statusLabel: '${_success?['state'] ?? 'COMPLETED'}',
                          reference: ref,
                          rows: rows,
                        );
                      },
                      icon: const Icon(Icons.share_rounded, size: 17, color: PayNoraColors.brandSecondary),
                      label: const Text('Send PDF', style: TextStyle(fontWeight: FontWeight.w800, color: PayNoraColors.brandSecondary)),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: () {
                        final ref = '${_success?['transfer_id'] ?? 'SM_TRF'}';
                        final amt = '$_symbol${_success?['source_amount'] ?? _amountCtrl.text}';
                        final rows = <List<String>>[
                          ['Reference', ref],
                          ['Recipient', _recipientNameCtrl.text],
                          ['Bank', '${_selectedBank?['name'] ?? ''}'],
                          ['Account Number', _accountCtrl.text.trim()],
                          ['Amount Sent', amt],
                          ['Transfer Fee', '$_symbol${_success?['estimated_fee'] ?? '0.00'}'],
                          ['Status', '${_success?['state'] ?? 'COMPLETED'}'],
                        ];
                        ReceiptPdfService.printReceiptPdf(
                          title: 'MerryPay Bank Transfer Receipt',
                          amountDisplay: amt,
                          statusLabel: '${_success?['state'] ?? 'COMPLETED'}',
                          reference: ref,
                          rows: rows,
                        );
                      },
                      icon: const Icon(Icons.print_rounded, size: 17, color: PayNoraColors.brandPrimary),
                      label: const Text('Print Receipt', style: TextStyle(fontWeight: FontWeight.w800, color: PayNoraColors.brandPrimary)),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 16),
              SizedBox(
                width: double.infinity,
                height: 52,
                child: ElevatedButton(
                  onPressed: () => Navigator.pop(context),
                  style: ElevatedButton.styleFrom(backgroundColor: PayNoraColors.brandPrimary),
                  child: const Text('Done', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
