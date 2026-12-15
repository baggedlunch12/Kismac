// kismac-crack: a JavaScript-only Kismet plugin.
//
// Kismet's web UI already shows captured WPA handshakes and PMKIDs and offers a
// pcap download. This adds the one missing step: a "Crack" panel on the Wi-Fi
// device details that stages the hashcat command for that pcap. It does not run
// anything itself -- the browser cannot -- it just hands you the file and the
// ready-to-run commands. Works wherever Kismet's web UI runs (Linux, macOS).

"use strict";

var local_uri_prefix = "";
if (typeof (KISMET_URI_PREFIX) !== 'undefined')
    local_uri_prefix = KISMET_URI_PREFIX;

// A filename-safe name for the network, from its SSID/common name, else its MAC.
function kismac_safe_name(data) {
    var n = data['kismet.device.base.commonname'];
    if (typeof n !== 'string' || n === '')
        n = data['kismet.device.base.macaddr'] || 'network';
    n = n.replace(/[^A-Za-z0-9._-]/g, '_').replace(/^[._]+/, '').replace(/[._]+$/, '');
    return n === '' ? 'network' : n;
}

// True when Kismet has a WPA handshake or a PMKID for this device.
function kismac_has_material(data) {
    try {
        var d = data['dot11.device'];
        if (d == null)
            return false;
        var hs = d['dot11.device.wpa_handshake_list'];
        if (hs != null && Object.keys(hs).length > 0)
            return true;
        var pmkid = d['dot11.device.pmkid_packet'];
        return pmkid != null && pmkid != 0;
    } catch (e) {
        return false;
    }
}

// HTML-escape, via jQuery's text() so we need no entity table.
function kismac_esc(text) {
    return $('<div>').text(text).html();
}

kismet_ui.AddDeviceDetail("kismac_crack", "Crack", 100, {
    filter: function (data) {
        try {
            return data['kismet.device.base.phyname'] === "IEEE802.11" &&
                kismac_has_material(data);
        } catch (e) {
            return false;
        }
    },
    draw: function (data, target, options, storage) {
        var d = data['dot11.device'] || {};
        var key = data['kismet.device.base.key'];
        var name = kismac_safe_name(data);

        var hs = d['dot11.device.wpa_handshake_list'];
        var has_hs = hs != null && Object.keys(hs).length > 0;
        var has_pmkid = d['dot11.device.pmkid_packet'] != null &&
            d['dot11.device.pmkid_packet'] != 0;

        var hashfile = name + '.hc22000';
        var convert = 'hcxpcapngtool -o ' + hashfile + ' ' + name + '.pcap';
        var crack = 'hashcat -m 22000 ' + hashfile + ' wordlist.txt';

        // Download links. Handshakes are per associated client; PMKID is one file.
        // Relative URLs, matching Kismet's own dot11 detail code.
        var downloads = '';
        if (has_hs) {
            for (var client in hs) {
                var label = (typeof kismet !== 'undefined' && kismet.censorMAC) ?
                    kismet.censorMAC(client) : client;
                downloads += '<div><a href="phy/phy80211/by-key/' + key +
                    '/device/' + client + '/pcap/handshake.pcap">' +
                    '<i class="fa fa-download"></i> Download handshake pcap (client ' +
                    kismac_esc(label) + ')</a></div>';
            }
        }
        if (has_pmkid) {
            downloads += '<div><a href="phy/phy80211/by-key/' + key +
                '/pcap/handshake-pmkid.pcap">' +
                '<i class="fa fa-download"></i> Download PMKID pcap</a></div>';
        }

        function cmd_block(id, text) {
            return '<div style="display:flex;align-items:center;gap:8px;margin:2px 0;">' +
                '<pre style="flex:1;margin:0;white-space:pre-wrap;word-break:break-all;">' +
                '<code>' + kismac_esc(text) + '</code></pre>' +
                '<button type="button" class="kismac-copy" data-copy="' + kismac_esc(text) +
                '" style="flex:none;">Copy</button></div>';
        }

        var html =
            '<div style="padding:5px;line-height:1.5;">' +
            '<p>Kismet captured crackable material for this network. Save the pcap, ' +
            'then run these commands in a terminal. Kismac does not crack it for you &mdash; ' +
            'you supply the wordlist and run hashcat.</p>' +
            (downloads ? '<div style="margin:6px 0;">' + downloads + '</div>' : '') +
            '<p style="margin-top:8px;"><b>1. Convert the pcap to a hashcat file</b></p>' +
            cmd_block('convert', convert) +
            '<p style="margin-top:8px;"><b>2. Crack it</b> (point hashcat at your wordlist)</p>' +
            cmd_block('crack', crack) +
            '<p style="color:#a00;margin-top:8px;"><i>Only crack handshakes for networks ' +
            'you own or are authorized to test.</i></p>' +
            '<p style="font-size:0.9em;color:#777;">Needs <code>hcxtools</code> and ' +
            '<code>hashcat</code> (<code>sudo apt install hcxtools hashcat</code> on Ubuntu, ' +
            '<code>brew install hcxtools hashcat</code> on macOS). Save the downloaded pcap ' +
            'as <code>' + kismac_esc(name + '.pcap') + '</code>, or edit the filename in the ' +
            'commands to match where you saved it.</p>' +
            '</div>';

        target.html(html);

        // Wire the Copy buttons. navigator.clipboard needs a secure context
        // (localhost counts); fall back to selecting the command text.
        target.find('.kismac-copy').on('click', function () {
            var text = $(this).attr('data-copy');
            var button = $(this);
            function flash() {
                var old = button.text();
                button.text('Copied');
                setTimeout(function () { button.text(old); }, 1200);
            }
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(text).then(flash, function () {
                    window.prompt('Copy the command:', text);
                });
            } else {
                window.prompt('Copy the command:', text);
            }
        });
    }
});

// Module marker so this file is a valid ES module for Kismet's dynamic loader.
export const kismac_crack = 1;
