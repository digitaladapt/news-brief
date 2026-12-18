"""Initial source list for the news brief (seed data).

Sections: world, us, local, tech, security, science, homelab.
kinds: rss (default), reddit (url = subreddit name), kev (CISA KEV json).
"""

SEED_SOURCES = [
    # --- world -------------------------------------------------------------
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml", "world", "rss"),
    ("BBC News (top)", "https://feeds.bbci.co.uk/news/rss.xml", "world", "rss"),
    ("NPR World", "https://feeds.npr.org/1004/rss.xml", "world", "rss"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml", "world", "rss"),
    ("France 24", "https://www.france24.com/en/rss", "world", "rss"),
    ("Deutsche Welle", "https://rss.dw.com/rdf/rss-en-all", "world", "rss"),
    ("CBC World", "https://www.cbc.ca/webfeed/rss/rss-world", "world", "rss"),
    ("Sky News World", "https://feeds.skynews.com/feeds/rss/world.xml", "world", "rss"),
    ("NYT World", "https://rss.nytimes.com/services/xml/rss/nyt/World.xml", "world", "rss"),
    # --- us ----------------------------------------------------------------
    ("NPR News", "https://feeds.npr.org/1001/rss.xml", "us", "rss"),
    ("NPR Politics", "https://feeds.npr.org/1014/rss.xml", "us", "rss"),
    ("NYT US", "https://rss.nytimes.com/services/xml/rss/nyt/US.xml", "us", "rss"),
    ("NYT HomePage", "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml", "us", "rss"),
    ("Washington Post National", "https://feeds.washingtonpost.com/rss/national", "us", "rss"),
    ("Politico", "https://rss.politico.com/politics-news.xml", "us", "rss"),
    ("The Hill", "https://thehill.com/feed/", "us", "rss"),
    ("Axios", "https://api.axios.com/feed/", "us", "rss"),
    ("ProPublica", "https://www.propublica.org/feeds/propublica/main", "us", "rss"),
    ("The Conversation US", "https://theconversation.com/us/articles.atom", "us", "rss"),
    # --- local (Virginia / New River Valley / Radford) ----------------------
    ("Cardinal News", "https://cardinalnews.org/feed/", "local", "rss"),
    ("Virginia Mercury", "https://virginiamercury.com/feed/", "local", "rss"),
    ("Roanoke Times (Google News)", "https://news.google.com/rss/search?q=site%3Aroanoke.com+when%3A2d&hl=en-US&gl=US&ceid=US:en", "local", "rss"),
    ("WSLS 10 (Roanoke)", "https://www.wsls.com/arc/outboundfeeds/rss/?outputType=xml", "local", "rss"),
    ("WDBJ7 (Roanoke)", "https://www.wdbj7.com/arc/outboundfeeds/rss/", "local", "rss"),
    ("WVVA (Bluefield)", "https://www.wvva.com/arc/outboundfeeds/rss/", "local", "rss"),
    ("City of Radford News", "https://www.radfordva.gov/RSSFeed.aspx?ModID=1&CID=All-newsflash.xml", "local", "rss"),
    ("City of Radford Alerts", "https://www.radfordva.gov/RSSFeed.aspx?ModID=63&CID=All-0", "local", "rss"),
    ("City of Radford Calendar", "https://www.radfordva.gov/RSSFeed.aspx?ModID=58&CID=All-calendar.xml", "local", "rss"),
    ("VT News (Google News)", "https://news.google.com/rss/search?q=site%3Anews.vt.edu+when%3A3d&hl=en-US&gl=US&ceid=US:en", "local", "rss"),
    ("VT Notices & IT (Google News)", "https://news.google.com/rss/search?q=site%3Anews.vt.edu%2Fnotices+when%3A14d&hl=en-US&gl=US&ceid=US:en", "local", "rss"),
    ("Radford University News (Google News)", "https://news.google.com/rss/search?q=site%3Aradford.edu+when%3A7d&hl=en-US&gl=US&ceid=US:en", "local", "rss"),
    (
        "Google News: Radford / NRV",
        "https://news.google.com/rss/search?q=(%22Radford%2C+Virginia%22+OR+%22New+River+Valley%22+OR+%22Radford+University%22)+when:3d&hl=en-US&gl=US&ceid=US:en",
        "local",
        "rss",
    ),
    # --- tech --------------------------------------------------------------
    ("Hacker News", "https://news.ycombinator.com/rss", "tech", "rss"),
    ("Lobsters", "https://lobste.rs/rss", "tech", "rss"),
    ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index", "tech", "rss"),
    ("The Register", "https://www.theregister.com/headlines.atom", "tech", "rss"),
    ("Phoronix", "https://www.phoronix.com/rss.php", "tech", "rss"),
    ("LWN", "https://lwn.net/headlines/rss", "tech", "rss"),
    ("The Verge", "https://www.theverge.com/rss/index.xml", "tech", "rss"),
    ("TechCrunch", "https://techcrunch.com/feed/", "tech", "rss"),
    ("Wired", "https://www.wired.com/feed/rss", "tech", "rss"),
    ("ZDNET", "https://www.zdnet.com/news/rss.xml", "tech", "rss"),
    ("Hackaday", "https://hackaday.com/blog/feed/", "tech", "rss"),
    ("ServeTheHome", "https://www.servethehome.com/feed/", "tech", "rss"),
    ("Jeff Geerling", "https://www.jeffgeerling.com/blog.xml", "tech", "rss"),
    # --- security ----------------------------------------------------------
    ("CISA Advisories", "https://www.cisa.gov/cybersecurity-advisories/all.xml", "security", "rss"),
    (
        "CISA KEV (new additions)",
        "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json",
        "security",
        "kev",
    ),
    ("BleepingComputer", "https://www.bleepingcomputer.com/feed/", "security", "rss"),
    ("The Hacker News", "https://thehackernews.com/feeds/posts/default", "security", "rss"),
    ("Krebs on Security", "https://krebsonsecurity.com/feed/", "security", "rss"),
    ("SANS ISC", "https://isc.sans.edu/rssfeed_full.xml", "security", "rss"),
    ("Risky Business", "https://risky.biz/feeds/risky-business-news/", "security", "rss"),
    ("Ubuntu Security Notices", "https://ubuntu.com/security/notices/rss.xml", "security", "rss"),
    # --- science -----------------------------------------------------------
    ("Ars Science", "https://feeds.arstechnica.com/arstechnica/science", "science", "rss"),
    ("Quanta Magazine", "https://www.quantamagazine.org/feed/", "science", "rss"),
    ("Nature", "https://www.nature.com/nature.rss", "science", "rss"),
    ("NASA", "https://www.nasa.gov/rss/dyn/breaking_news.rss", "science", "rss"),
    # --- homelab / selfhosted community (Reddit via Arctic Shift API) -------
    ("r/selfhosted", "selfhosted", "homelab", "reddit"),
    ("r/homelab", "homelab", "homelab", "reddit"),
    ("r/sysadmin", "sysadmin", "homelab", "reddit"),
    ("r/linux", "linux", "homelab", "reddit"),
    ("r/HomeAssistant", "HomeAssistant", "homelab", "reddit"),
    ("r/LocalLLaMA", "LocalLLaMA", "homelab", "reddit"),
]
