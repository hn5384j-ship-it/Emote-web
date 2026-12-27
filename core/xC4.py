# ═══════════════════════════════════════════════════════════════
#  xC4.py — Free Fire TCP Core Helpers (FULL FIXED)
#  - bytes serialization fix (DeCode_PackEt error)
#  - Emote_k fixed ID 804266880
#  - TANBIR YT style packet generation
# ═══════════════════════════════════════════════════════════════

import time
import json
import struct
import random
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

try:
    from protobuf_decoder.protobuf_decoder import Parser
    _HAS_PARSER = True
except Exception:
    _HAS_PARSER = False
    Parser = None


# ═══════════════════════════════════════════════════════════════
#  PROTOBUF HELPERS
# ═══════════════════════════════════════════════════════════════

def _encode_varint(n):
    if n < 0:
        return b""
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _decode_varint(data, offset):
    result = 0
    shift = 0
    while offset < len(data):
        b = data[offset]
        offset += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, offset
        shift += 7
        if shift > 64:
            return None, offset
    return None, offset


async def CrEaTe_ProTo(fields):
    """ডিকশনারি → প্রোটোবাফ বাইট"""
    buf = bytearray()
    for fn in sorted(int(k) for k in fields.keys()):
        value = fields[fn] if fn in fields else fields.get(str(fn))
        if value is None:
            continue
        if isinstance(value, bool):
            buf.extend(_encode_varint((fn << 3) | 0))
            buf.extend(_encode_varint(1 if value else 0))
        elif isinstance(value, int):
            buf.extend(_encode_varint((fn << 3) | 0))
            buf.extend(_encode_varint(value))
        elif isinstance(value, str):
            enc = value.encode("utf-8")
            buf.extend(_encode_varint((fn << 3) | 2))
            buf.extend(_encode_varint(len(enc)))
            buf.extend(enc)
        elif isinstance(value, (bytes, bytearray)):
            buf.extend(_encode_varint((fn << 3) | 2))
            buf.extend(_encode_varint(len(value)))
            buf.extend(value)
        elif isinstance(value, dict):
            sub = await CrEaTe_ProTo(value)
            buf.extend(_encode_varint((fn << 3) | 2))
            buf.extend(_encode_varint(len(sub)))
            buf.extend(sub)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    sub = await CrEaTe_ProTo(item)
                    buf.extend(_encode_varint((fn << 3) | 2))
                    buf.extend(_encode_varint(len(sub)))
                    buf.extend(sub)
                elif isinstance(item, int):
                    buf.extend(_encode_varint((fn << 3) | 0))
                    buf.extend(_encode_varint(item))
                elif isinstance(item, str):
                    enc = item.encode("utf-8")
                    buf.extend(_encode_varint((fn << 3) | 2))
                    buf.extend(_encode_varint(len(enc)))
                    buf.extend(enc)
    return bytes(buf)


def DeCodE_ProTo(data):
    """প্রোটোবাফ বাইট → ডিকশনারি (bytes → hex স্ট্রিং)"""
    result = {}
    offset = 0
    while offset < len(data):
        tag, offset = _decode_varint(data, offset)
        if tag is None:
            break
        wire_type = tag & 0x07
        field_num = str(tag >> 3)
        if wire_type == 0:
            val, offset = _decode_varint(data, offset)
            result[field_num] = {"type": "int", "data": val}
        elif wire_type == 2:
            length, offset = _decode_varint(data, offset)
            if length is None or offset + length > len(data):
                break
            val_bytes = data[offset:offset + length]
            offset += length
            try:
                result[field_num] = {"type": "str", "data": val_bytes.decode("utf-8")}
            except Exception:
                # ⭐ bytes → hex স্ট্রিং (JSON সিরিয়ালাইজযোগ্য)
                result[field_num] = {"type": "bytes", "data": val_bytes.hex()}
        elif wire_type == 1:
            if offset + 8 > len(data):
                break
            offset += 8
        elif wire_type == 5:
            if offset + 4 > len(data):
                break
            offset += 4
        else:
            break
    return result


async def Fix_PackEt(parsed_results):
    """protobuf_decoder এর রেজাল্ট ফিক্স (bytes → hex)"""
    result_dict = {}
    for result in parsed_results:
        field_data = {"wire_type": result.wire_type}
        if result.wire_type == "varint":
            field_data["data"] = result.data
        elif result.wire_type == "string":
            field_data["data"] = result.data
        elif result.wire_type == "bytes":
            val = result.data
            field_data["data"] = val.hex() if isinstance(val, (bytes, bytearray)) else str(val)
        elif result.wire_type == "length_delimited":
            field_data["data"] = await Fix_PackEt(result.data.results)
        result_dict[result.field] = field_data
    return result_dict


async def DeCode_PackEt(hex_data):
    """এনক্রিপ্টেড/প্লেইন প্যাকেট → JSON স্ট্রিং"""
    try:
        if _HAS_PARSER:
            parsed_results = Parser().parse(hex_data)
            parsed_results_dict = await Fix_PackEt(parsed_results)
            return json.dumps(parsed_results_dict, ensure_ascii=False, default=str)
        else:
            raw = bytes.fromhex(hex_data) if isinstance(hex_data, str) else hex_data
            proto = DeCodE_ProTo(raw)
            return json.dumps(proto, ensure_ascii=False, default=str)
    except Exception as e:
        print(f"DeCode_PackEt error: {e}")
        return None


def PrOtO(hex_data):
    """প্যাকেট → ডিকশনারি (sync)"""
    try:
        if _HAS_PARSER:
            parsed = Parser().parse(hex_data)
            return {str(r.field): {"type": r.wire_type, "data": r.data} for r in parsed}
        raw = bytes.fromhex(hex_data) if isinstance(hex_data, str) else hex_data
        return DeCodE_ProTo(raw)
    except Exception:
        return {}


# ═══════════════════════════════════════════════════════════════
#  CRYPTO / ENCRYPTION HELPERS
# ═══════════════════════════════════════════════════════════════

async def EnC_PacKeT(packet_hex, key, iv):
    """প্যাকেট হেক্স → এনক্রিপ্টেড হেক্স"""
    cipher = AES.new(key, AES.MODE_CBC, iv)
    packet_bytes = bytes.fromhex(packet_hex)
    padded = pad(packet_bytes, AES.block_size)
    return cipher.encrypt(padded).hex()


async def DEc_PacKeT(packet_hex, key, iv):
    """এনক্রিপ্টেড হেক্স → ডিক্রিপ্টেড হেক্স"""
    cipher = AES.new(key, AES.MODE_CBC, iv)
    packet_bytes = bytes.fromhex(packet_hex)
    decrypted = unpad(cipher.decrypt(packet_bytes), AES.block_size)
    return decrypted.hex()


async def DecodE_HeX(number):
    """সংখ্যা → হেক্স স্ট্রিং (জোড় দৈর্ঘ্য)"""
    hex_str = hex(int(number))[2:]
    if len(hex_str) % 2 != 0:
        hex_str = "0" + hex_str
    return hex_str.upper()


async def EnC_Uid(uid, Tp="Uid"):
    """UID → varint হেক্স"""
    try:
        uid_int = int(uid)
    except Exception:
        return ""
    e = []
    H = uid_int
    while H:
        e.append((H & 0x7F) | (0x80 if H > 0x7F else 0))
        H >>= 7
    return bytes(e).hex() if Tp == "Uid" else None


def Encrypt_ID(uid):
    """UID → এনক্রিপ্টেড হেক্স (friend request)"""
    try:
        uid_int = int(uid)
    except Exception:
        return ""
    raw = struct.pack(">Q", uid_int)
    return raw.hex()


async def encrypt_api(data, key, iv):
    """API প্যাকেট এনক্রিপ্ট"""
    cipher = AES.new(key, AES.MODE_CBC, iv)
    if isinstance(data, str):
        data = bytes.fromhex(data)
    return cipher.encrypt(pad(data, AES.block_size)).hex()


# ═══════════════════════════════════════════════════════════════
#  PACKET GENERATION
# ═══════════════════════════════════════════════════════════════

async def GeneRaTePk(Pk, N, K, V):
    """প্যাকেট এনক্রিপ্ট + হেডার বসিয়ে ফাইনাল বাইট রিটার্ন"""
    PkEnc = await EnC_PacKeT(Pk, K, V)
    _ = await DecodE_HeX(int(len(PkEnc) // 2))
    if len(_) == 2:
        HeadEr = N + "000000"
    elif len(_) == 3:
        HeadEr = N + "00000"
    elif len(_) == 4:
        HeadEr = N + "0000"
    elif len(_) == 5:
        HeadEr = N + "000"
    else:
        print('ErroR => GeneRatinG ThE PacKeT !!')
        return None
    return bytes.fromhex(HeadEr + _ + PkEnc)


# ═══════════════════════════════════════════════════════════════
#  EMOTE PACKET — FIXED (804266880)
# ═══════════════════════════════════════════════════════════════

async def Emote_k(TarGeT, idT, K, V, region):
    """ইমোট প্যাকেট — ফিক্সড আইডি 804266880"""
    fields = {
        1: 21,
        2: {
            1: 804266880,      # ⭐ ফিক্সড: 804266360 → 804266880
            2: 909000001,
            5: {
                1: int(TarGeT),
                3: int(idT),
            }
        }
    }
    if region.lower() == "ind":
        packet = '0514'
    elif region.lower() == "bd":
        packet = "0519"
    else:
        packet = "0515"
    return await GeneRaTePk((await CrEaTe_ProTo(fields)).hex(), packet, K, V)


# ═══════════════════════════════════════════════════════════════
#  OTHER COMMON FUNCTIONS
# ═══════════════════════════════════════════════════════════════

async def ExiT(idT, K, V):
    fields = {1: 7, 2: {1: idT}}
    return await GeneRaTePk((await CrEaTe_ProTo(fields)).hex(), '0515', K, V)


async def xBunnEr():
    bN = [
        902000126, 902000154, 902000003, 902027018, 902027027, 902039014,
        902040027, 902042011, 902048021, 902048018, 902000027, 902000078,
        902000013, 902000093, 902000100, 902000117, 902000111, 902000151,
        902000207, 902000203, 902027016, 902027018, 902033016, 902055006,
        902055003
    ]
    return random.choice(bN)


async def ArA_CoLor():
    Tp = [
        "32CD32", "00BFFF", "00FA9A", "90EE90", "FF4500", "FF6347", "FF69B4",
        "FF8C00", "FFD700", "FFDAB9", "F0F0F0", "F0E68C", "D3D3D3",
        "A9A9A9", "D2691E", "CD853F", "BC8F8F", "6A5ACD", "483D8B", "4682B4",
        "9370DB", "C71585", "FFA07A"
    ]
    return random.choice(Tp)


async def xSEndMsg(Msg, Tp, Tp2, id, K, V):
    feilds = {
        1: id, 2: Tp2, 3: Tp, 4: Msg, 5: 1735129800, 7: 2,
        9: {
            1: "[FFFFFF]TANBIR YT", 2: int(await xBunnEr()), 3: 901048020, 4: 330,
            5: 1001000001, 8: "xBesTo - C4", 10: 1, 11: 1, 13: {1: 2},
            14: {
                1: 12484827014, 2: 8,
                3: "\u0010\u0015\b\n\u000b\u0013\f\u000f\u0011\u0004\u0007\u0002\u0003\r\u000e\u0012\u0001\u0005\u0006"
            },
            12: 0
        },
        10: "en", 13: {3: 1}
    }
    Pk = (await CrEaTe_ProTo(feilds)).hex()
    Pk = "080112" + await EnC_Uid(len(Pk) // 2, Tp='Uid') + Pk
    return await GeneRaTePk(Pk, '1201', K, V)


async def xSEndMsgsQ(Msg, id, K, V, region="BD"):
    avatar = await xBunnEr()
    fields = {
        1: id, 2: id, 4: Msg, 5: 1756580149, 8: 904990072,
        9: {
            1: "[FFFFFF]TANBIR YT", 2: avatar, 3: 2, 4: 329,
            5: 1001000001, 6: 66, 7: 66, 8: "xBe4!sTo - C4",
            9: 66, 10: 66, 11: 66, 12: 66,
            13: {1: 68, 2: 67},
            14: {
                1: 1158053040, 2: 8,
                3: b"\x10\x15\x08\x0A\x0B\x15\x0C\x0F\x11\x04\x07\x02\x03\x0D\x0E\x12\x01\x05\x06"
            }
        },
        10: "en",
        13: {66: 66, 66: 66},
        14: {
            11: {
                1: 3, 2: 7, 3: 170, 4: 999,
                5: 1, 6: region, 7: 2, 8: 2, 9: 2
            }
        }
    }
    Pk = (await CrEaTe_ProTo(fields)).hex()
    Pk = "080112" + await EnC_Uid(len(Pk) // 2, Tp='Uid') + Pk
    return await GeneRaTePk(Pk, '1201', K, V)


async def xSEndMsgsQ1(Msg, id, K, V, region="BD"):
    return await xSEndMsgsQ(Msg, id, K, V, region)


async def AutH_Chat(T, uid, code, K, V):
    fields = {1: T, 2: {1: uid, 3: "en", 4: str(code)}}
    return await GeneRaTePk((await CrEaTe_ProTo(fields)).hex(), '1215', K, V)


async def AuthClan(CLan_Uid, AuTh, K, V):
    fields = {1: 3, 2: {1: int(CLan_Uid), 2: 1, 4: str(AuTh)}}
    return await GeneRaTePk((await CrEaTe_ProTo(fields)).hex(), '1201', K, V)


async def GeTSQDaTa(D):
    uid = D['5']['data']['1']['data']
    chat_code = D["5"]["data"]["17"]["data"]
    squad_code = D["5"]["data"]["31"]["data"]
    return uid, chat_code, squad_code


async def GeT_Status(PLayer_Uid, K, V):
    PLayer_Uid = await EnC_Uid(PLayer_Uid, Tp='Uid')
    if len(PLayer_Uid) == 8:
        Pk = f'080112080a04{PLayer_Uid}1005'
    elif len(PLayer_Uid) == 10:
        Pk = f"080112090a05{PLayer_Uid}1005"
    return await GeneRaTePk(Pk, '0f15', K, V)