"""Airport and airline names for the ticket desk (FR-7.2).

Staff type an IATA code (or pick from the list) and see the full airport name; the airline is worked out from
the flight number's 2-character code (F3 1823 → flyadeal), so nobody types the airline by hand.
The lists cover the India ⇄ Gulf routes this office books; any other code is kept as typed.
"""
import re

# code: (city, airport, country)
AIRPORTS = {
    # India – home airports first
    "LKO": ("Lucknow", "Chaudhary Charan Singh International", "India"),
    "GOP": ("Gorakhpur", "Gorakhpur Airport", "India"),
    "KBK": ("Kushinagar", "Kushinagar International", "India"),
    "VNS": ("Varanasi", "Lal Bahadur Shastri International", "India"),
    "AYJ": ("Ayodhya", "Maharishi Valmiki International", "India"),
    "KNU": ("Kanpur", "Kanpur Airport", "India"),
    "PAT": ("Patna", "Jay Prakash Narayan International", "India"),
    "GAY": ("Gaya", "Gaya Airport", "India"),
    "DBR": ("Darbhanga", "Darbhanga Airport", "India"),
    "IXR": ("Ranchi", "Birsa Munda Airport", "India"),
    "DEL": ("Delhi", "Indira Gandhi International", "India"),
    "BOM": ("Mumbai", "Chhatrapati Shivaji Maharaj International", "India"),
    "CCU": ("Kolkata", "Netaji Subhas Chandra Bose International", "India"),
    "HYD": ("Hyderabad", "Rajiv Gandhi International", "India"),
    "MAA": ("Chennai", "Chennai International", "India"),
    "BLR": ("Bengaluru", "Kempegowda International", "India"),
    "COK": ("Kochi", "Cochin International", "India"),
    "CCJ": ("Kozhikode", "Calicut International", "India"),
    "TRV": ("Thiruvananthapuram", "Trivandrum International", "India"),
    "CNN": ("Kannur", "Kannur International", "India"),
    "IXE": ("Mangaluru", "Mangalore International", "India"),
    "TRZ": ("Tiruchirappalli", "Tiruchirappalli International", "India"),
    "AMD": ("Ahmedabad", "Sardar Vallabhbhai Patel International", "India"),
    "JAI": ("Jaipur", "Jaipur International", "India"),
    "ATQ": ("Amritsar", "Sri Guru Ram Dass Jee International", "India"),
    "IXC": ("Chandigarh", "Chandigarh International", "India"),
    "SXR": ("Srinagar", "Sheikh ul-Alam International", "India"),
    "GAU": ("Guwahati", "Lokpriya Gopinath Bordoloi International", "India"),
    "IXB": ("Bagdogra", "Bagdogra Airport", "India"),
    "BBI": ("Bhubaneswar", "Biju Patnaik International", "India"),
    "PNQ": ("Pune", "Pune Airport", "India"),
    "NAG": ("Nagpur", "Dr. Babasaheb Ambedkar International", "India"),
    "IDR": ("Indore", "Devi Ahilyabai Holkar Airport", "India"),
    "GOI": ("Goa", "Dabolim Airport", "India"),
    "GOX": ("Goa", "Manohar International (Mopa)", "India"),
    # Saudi Arabia
    "JED": ("Jeddah", "King Abdulaziz International", "Saudi Arabia"),
    "RUH": ("Riyadh", "King Khalid International", "Saudi Arabia"),
    "DMM": ("Dammam", "King Fahd International", "Saudi Arabia"),
    "MED": ("Madinah", "Prince Mohammad bin Abdulaziz International", "Saudi Arabia"),
    "TIF": ("Taif", "Taif International", "Saudi Arabia"),
    "AHB": ("Abha", "Abha International", "Saudi Arabia"),
    "TUU": ("Tabuk", "Prince Sultan bin Abdulaziz Airport", "Saudi Arabia"),
    "ELQ": ("Qassim", "Prince Naif bin Abdulaziz International", "Saudi Arabia"),
    "GIZ": ("Jazan", "King Abdullah bin Abdulaziz Airport", "Saudi Arabia"),
    "HAS": ("Hail", "Hail International", "Saudi Arabia"),
    "YNB": ("Yanbu", "Prince Abdul Mohsin bin Abdulaziz Airport", "Saudi Arabia"),
    "HOF": ("Al-Ahsa", "Al-Ahsa International", "Saudi Arabia"),
    "AJF": ("Al Jouf", "Al Jouf Airport", "Saudi Arabia"),
    "EAM": ("Najran", "Najran Airport", "Saudi Arabia"),
    "ULH": ("AlUla", "Prince Abdul Majeed bin Abdulaziz International", "Saudi Arabia"),
    # UAE
    "DXB": ("Dubai", "Dubai International", "UAE"),
    "DWC": ("Dubai", "Al Maktoum International", "UAE"),
    "AUH": ("Abu Dhabi", "Zayed International", "UAE"),
    "SHJ": ("Sharjah", "Sharjah International", "UAE"),
    "RKT": ("Ras Al Khaimah", "Ras Al Khaimah International", "UAE"),
    "FJR": ("Fujairah", "Fujairah International", "UAE"),
    # Kuwait, Qatar, Oman, Bahrain
    "KWI": ("Kuwait City", "Kuwait International", "Kuwait"),
    "DOH": ("Doha", "Hamad International", "Qatar"),
    "MCT": ("Muscat", "Muscat International", "Oman"),
    "SLL": ("Salalah", "Salalah International", "Oman"),
    "BAH": ("Manama", "Bahrain International", "Bahrain"),
    # common transit / other
    "IST": ("Istanbul", "Istanbul Airport", "Turkey"),
    "CAI": ("Cairo", "Cairo International", "Egypt"),
    "AMM": ("Amman", "Queen Alia International", "Jordan"),
    "CMB": ("Colombo", "Bandaranaike International", "Sri Lanka"),
    "KTM": ("Kathmandu", "Tribhuvan International", "Nepal"),
    "DAC": ("Dhaka", "Hazrat Shahjalal International", "Bangladesh"),
}

# IATA airline designator (first two characters of the flight number): name
AIRLINES = {
    "AI": "Air India", "IX": "Air India Express", "6E": "IndiGo", "SG": "SpiceJet", "QP": "Akasa Air",
    "UK": "Vistara", "9I": "Alliance Air", "I5": "AIX Connect",
    "SV": "Saudia", "XY": "flynas", "F3": "flyadeal",
    "EK": "Emirates", "FZ": "flydubai", "EY": "Etihad Airways", "G9": "Air Arabia", "3L": "Air Arabia Abu Dhabi",
    "QR": "Qatar Airways", "WY": "Oman Air", "OV": "SalamAir", "GF": "Gulf Air",
    "KU": "Kuwait Airways", "J9": "Jazeera Airways",
    "TK": "Turkish Airlines", "PC": "Pegasus Airlines", "MS": "EgyptAir", "RJ": "Royal Jordanian",
    "UL": "SriLankan Airlines", "BG": "Biman Bangladesh", "RA": "Nepal Airlines",
}

_BY_CITY = {}
for _code, (_city, _name, _country) in AIRPORTS.items():
    _BY_CITY.setdefault(_city.lower(), _code)


def airport_code(text):
    """What staff typed in From / To → an airport code. 'jed', 'JED – Jeddah…' and 'Jeddah' all give 'JED'."""
    t = (text or "").strip()
    head = re.split(r"[\s–-]", t, maxsplit=1)[0].upper() if t else ""
    if head in AIRPORTS:
        return head
    return _BY_CITY.get(t.lower()) or _BY_CITY.get(head.lower()) or t.upper()[:4]


def airport_label(code):
    """'JED' → 'Jeddah – King Abdulaziz International, Saudi Arabia' ('' when the code is not in the list)."""
    a = AIRPORTS.get((code or "").upper())
    return f"{a[0]} – {a[1]}, {a[2]}" if a else ""


def clean_flight(no):
    """'f31823' / 'F3-1823' / 'F3 1823' → 'F3 1823'."""
    s = re.sub(r"[^A-Z0-9]", "", (no or "").upper())
    m = re.fullmatch(r"([A-Z0-9]{2})(\d{1,4}[A-Z]?)", s)
    return f"{m.group(1)} {m.group(2)}" if m and not m.group(1).isdigit() else (no or "").strip().upper()


def airline_from_flight(no):
    """'F3 1823' → 'flyadeal'; an unknown code gives the code itself; no flight number gives None."""
    s = re.sub(r"[^A-Z0-9]", "", (no or "").upper())
    if len(s) < 3:
        return None
    return AIRLINES.get(s[:2], s[:2])
