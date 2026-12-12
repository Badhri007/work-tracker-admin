import os
import secrets
import pandas as pd
import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv()


def get_secret(key):
    if key in st.secrets:
        return st.secrets[key]
    return os.getenv(key)


SUPABASE_URL = get_secret("SUPABASE_URL")
SUPABASE_SECRET_KEY = get_secret("SUPABASE_SECRET_KEY")
MANAGER_PASSWORD = get_secret("MANAGER_PASSWORD")
REPO_URL = "https://github.com/YOUR_ORG/work-tracker"  # <-- Update with your Step 2 repo URL

HEADERS = {"apikey": SUPABASE_SECRET_KEY, "Content-Type": "application/json"}

st.set_page_config(page_title="WorkTime Manager Portal", layout="wide")

# --- SIMPLE PASSWORD GATE ---
if not st.session_state.get("authenticated"):
    st.title("WorkTime Manager Login")
    pwd = st.text_input("Manager Password", type="password")
    if st.button("Login"):
        if pwd == MANAGER_PASSWORD:
            st.session_state["authenticated"] = True
            st.rerun()
        else:
            st.error("Incorrect password.")
    st.stop()

st.title("WorkTime Manager Portal")

tab1, tab2, tab3 = st.tabs([
    "1. Analytics & Triage",
    "2. Onboard Freelancers",
    "3. Manage Org Rules",
])

# ==========================================
# TAB 1: ANALYTICS & 1-CLICK TRIAGE
# ==========================================
with tab1:
    res = requests.get(
        f"{SUPABASE_URL}/rest/v1/daily_logs",
        params={"select": "*"},
        headers=HEADERS,
        timeout=10,
    )
    if res.status_code != 200 or not res.json():
        st.info("No activity logs yet. Onboard a freelancer in Tab 2 and click 'Start Work'.")
    else:
        df = pd.DataFrame(res.json())
        df["minutes"] = (df["seconds"] / 60).round(1)
        df["hours"] = (df["seconds"] / 3600).round(2)

        selected_user = st.sidebar.selectbox("Freelancer", ["All"] + sorted(df["user_id"].unique()))
        selected_day = st.sidebar.selectbox("Date", ["All"] + sorted(df["day"].unique(), reverse=True))
        if selected_user != "All":
            df = df[df["user_id"] == selected_user]
        if selected_day != "All":
            df = df[df["day"] == selected_day]

        work_hrs = df[df["category"] == "Work"]["hours"].sum()
        non_work_hrs = df[df["category"] == "Non-Work"]["hours"].sum()
        unclass_hrs = df[df["category"] == "Unclassified"]["hours"].sum()
        tracked_total = work_hrs + non_work_hrs
        focus_pct = (work_hrs / tracked_total * 100) if tracked_total > 0 else 0

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Work Hours", f"{work_hrs:.2f} hrs")
        c2.metric("Non-Work Hours", f"{non_work_hrs:.2f} hrs")
        c3.metric("Focus Ratio", f"{focus_pct:.1f}%")
        c4.metric("Needs Review", f"{unclass_hrs:.2f} hrs")

        unclassified = df[df["category"] == "Unclassified"]
        if not unclassified.empty:
            st.subheader("Unclassified Items — Click Once to Classify for Entire Team")
            for _, row in unclassified[["app", "domain"]].drop_duplicates().iterrows():
                is_browser = row["domain"] not in {"-", "unknown"}
                pattern = row["domain"] if is_browser else row["app"]
                match_type = "domain" if is_browser else "app"

                col_a, col_b, col_c = st.columns([3, 1, 1])
                col_a.write(f"**{pattern}** (`{match_type}`)")

                def apply_rule(cat, p=pattern, m=match_type):
                    requests.post(
                        f"{SUPABASE_URL}/rest/v1/org_rules",
                        headers={**HEADERS, "Prefer": "resolution=merge-duplicates"},
                        json={
                            "pattern": p,
                            "match_type": m,
                            "category": cat,
                            "idle_timeout": 180 if (m == "app" and cat == "Work") else 60,
                        },
                        timeout=5,
                    )
                    filter_col = "domain" if m == "domain" else "app"
                    requests.patch(
                        f"{SUPABASE_URL}/rest/v1/daily_logs",
                        params={filter_col: f"eq.{p}", "category": "eq.Unclassified"},
                        headers=HEADERS,
                        json={"category": cat},
                        timeout=5,
                    )
                    st.rerun()

                if col_b.button("Mark Work", key=f"w_{pattern}"):
                    apply_rule("Work")
                if col_c.button("Mark Non-Work", key=f"nw_{pattern}"):
                    apply_rule("Non-Work")

        st.divider()

        col1, col2 = st.columns(2)
        with col1:
            st.subheader("Hours by Freelancer & Category")
            chart_df = df.pivot_table(
                index="user_id", columns="category", values="hours", aggfunc="sum", fill_value=0
            )
            st.bar_chart(chart_df)
        with col2:
            st.subheader("Top Apps & Domains (Minutes)")
            df["label"] = df.apply(
                lambda r: f"{r['app']} ({r['profile']} - {r['domain']})" if r["domain"] != "-" else r["app"],
                axis=1,
            )
            st.bar_chart(df.groupby("label")["minutes"].sum().sort_values(ascending=False).head(10))

        st.subheader("Detailed Activity Breakdown")
        st.dataframe(
            df[["day", "user_id", "category", "app", "profile", "domain", "minutes"]].sort_values(
                "minutes", ascending=False
            ),
            use_container_width=True,
            hide_index=True,
        )

# ==========================================
# TAB 2: REAL-TIME FREELANCER ONBOARDING
# ==========================================
with tab2:
    st.subheader("Invite a New Freelancer")
    with st.form("add_user", clear_on_submit=True):
        col1, col2 = st.columns(2)
        name = col1.text_input("Full Name", placeholder="e.g., Alex Rivera")
        user_id = col2.text_input("User ID (no spaces)", placeholder="e.g., alex_dev")
        submitted = st.form_submit_button("Generate Invite Token")

        if submitted:
            if not name.strip() or not user_id.strip():
                st.warning("Please enter both a Name and User ID.")
            else:
                token = f"wt_{secrets.token_hex(8)}"
                r = requests.post(
                    f"{SUPABASE_URL}/rest/v1/users",
                    headers=HEADERS,
                    json={"user_id": user_id.strip(), "name": name.strip(), "invite_token": token},
                    timeout=5,
                )
                if r.status_code in {200, 201}:
                    st.success(f"Onboarded **{name}**! Copy and send this message on Slack/Email:")
                    st.code(
                        f"Hi {name.strip()},\n\n"
                        f"Here is your WorkTime Tracker setup:\n"
                        f"1. Clone & install: git clone {REPO_URL} && cd work-tracker && ./install.sh\n"
                        f"2. Load the 'extension/' folder in Chrome/Brave (chrome://extensions -> Developer Mode -> Load Unpacked)\n"
                        f"3. Double-click 'start_tracker.command', click 'Start Work', and paste your Invite Token:\n\n"
                        f"Invite Token: {token}",
                        language="text",
                    )
                else:
                    st.error(f"Could not create user (User ID may already exist): {r.text}")

    st.divider()
    st.subheader("Active Freelancers")
    u_res = requests.get(
        f"{SUPABASE_URL}/rest/v1/users",
        params={"select": "user_id,name,invite_token,created_at", "order": "created_at.desc"},
        headers=HEADERS,
        timeout=5,
    )
    if u_res.status_code == 200 and u_res.json():
        users_df = pd.DataFrame(u_res.json())
        st.dataframe(users_df, use_container_width=True, hide_index=True)

        with st.expander("Revoke / Remove a Freelancer"):
            del_id = st.selectbox("Select User ID to remove", users_df["user_id"].tolist())
            if st.button("Remove Freelancer", type="primary"):
                requests.delete(
                    f"{SUPABASE_URL}/rest/v1/users",
                    params={"user_id": f"eq.{del_id}"},
                    headers=HEADERS,
                    timeout=5,
                )
                st.rerun()
    else:
        st.info("No freelancers onboarded yet.")

# ==========================================
# TAB 3: MANAGE REMOTE ORG RULES
# ==========================================
with tab3:
    st.subheader("Add or Update a Classification Rule")
    with st.form("add_rule", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
        pattern = c1.text_input("App Name or Domain", placeholder="e.g., Postman or figma.com")
        match_type = c2.selectbox("Type", ["app", "domain"])
        category = c3.selectbox("Category", ["Work", "Non-Work"])
        idle_timeout = c4.number_input("Idle Limit (sec)", min_value=30, max_value=600, value=180, step=30)

        if st.form_submit_button("Save Rule") and pattern.strip():
            requests.post(
                f"{SUPABASE_URL}/rest/v1/org_rules",
                headers={**HEADERS, "Prefer": "resolution=merge-duplicates"},
                json={
                    "pattern": pattern.strip(),
                    "match_type": match_type,
                    "category": category,
                    "idle_timeout": int(idle_timeout),
                },
                timeout=5,
            )
            st.success(f"Saved rule for **{pattern.strip()}**.")
            st.rerun()

    st.divider()
    st.subheader("Active Team Rules (Synced to All Freelancers Every 15 Mins)")
    r_res = requests.get(
        f"{SUPABASE_URL}/rest/v1/org_rules",
        params={"select": "*", "order": "match_type,pattern"},
        headers=HEADERS,
        timeout=5,
    )
    if r_res.status_code == 200 and r_res.json():
        rules_df = pd.DataFrame(r_res.json())
        st.dataframe(rules_df, use_container_width=True, hide_index=True)

        with st.expander("Delete a Rule"):
            del_pattern = st.selectbox("Select rule to delete", rules_df["pattern"].tolist())
            if st.button("Delete Rule"):
                requests.delete(
                    f"{SUPABASE_URL}/rest/v1/org_rules",
                    params={"pattern": f"eq.{del_pattern}"},
                    headers=HEADERS,
                    timeout=5,
                )
                st.rerun()
