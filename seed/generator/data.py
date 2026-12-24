# ruff: noqa
# One-off generator for the sample data, not app code.
"""Fictional sample data for TalentMatch. Every person and company here is invented."""

JDS = {
    "data_scientist.txt": """Junior Data Scientist
Company: Kredible Finance (fictional)
Location: Bengaluru, India (hybrid)

About the role
Kredible Finance lends to small businesses across India. Our data team builds credit-risk and customer models that decide who gets a loan and at what price. You will join a team of six data scientists and analysts.

What you will do
- Build and validate machine learning models for credit risk and customer churn.
- Write SQL to pull and clean data from our PostgreSQL warehouse.
- Run statistical analysis and A/B tests on product and pricing changes.
- Present results to product and risk teams with clear charts and dashboards.

Must have
- Python for data work (pandas, NumPy).
- SQL.
- Machine learning: regression, classification, model evaluation.
- Statistics: hypothesis testing, confidence intervals.
- At least 1 year of experience in a data role (internships count).
- Bachelor's degree in computer science, statistics, mathematics, engineering or similar.

Nice to have
- scikit-learn or XGBoost.
- A/B testing in a product setting.
- Tableau or Power BI.
- AWS (S3, SageMaker).
- NLP experience.

We will not consider applicants who cannot work from Bengaluru at least two days a week.
""",
    "sales_executive.txt": """B2B Sales Executive
Company: StackSprout Software (fictional SaaS)
Location: Mumbai, India (field + office)

About the role
StackSprout sells inventory and billing software to mid-sized retailers and distributors. You will own the full sales cycle for new accounts in Western India.

What you will do
- Find and qualify new business through cold calling, email and LinkedIn outreach.
- Run product demos and negotiate pricing and contract terms.
- Keep every lead and deal up to date in our CRM (HubSpot).
- Meet monthly revenue targets and report the pipeline weekly.

Must have
- B2B sales experience, at least 2 years.
- Lead generation and prospecting.
- Cold calling.
- Negotiation and closing.
- CRM use (HubSpot, Salesforce or Zoho CRM).
- Bachelor's degree in any subject.

Nice to have
- SaaS or software sales.
- Fluency in Hindi and English; Marathi or Gujarati is a plus.
- Market research.
- MS Excel for pipeline reporting.

Travel within Maharashtra and Gujarat is part of the job; applicants must have a valid two-wheeler or four-wheeler licence.
""",
    "staff_nurse.txt": """Staff Nurse - Medical/Surgical Ward
Hospital: Riverside Multispeciality Hospital (fictional)
Location: Kolkata, West Bengal

About the role
Riverside is a 300-bed hospital. We are hiring staff nurses for our medical and surgical wards, with rotation into the ICU after six months.

What you will do
- Provide direct patient care and monitor vital signs.
- Prepare and administer medication safely, following the five rights.
- Perform wound care and dressing, IV cannulation and catheter care.
- Keep accurate nursing records in our electronic medical record (EMR) system.
- Follow infection control protocols and respond to emergencies.

Must have
- B.Sc Nursing.
- Patient care.
- Medication administration.
- Wound care.
- IV cannulation.
- Basic Life Support (BLS) certification.
- At least 1 year of clinical experience (internship counts).

Nice to have
- ICU or critical care experience.
- EMR documentation.
- Infection control training.
- Phlebotomy.
- Bengali and Hindi.

A valid registration with the West Bengal Nursing Council (or willingness to transfer registration) is mandatory.
""",
}

# layout: pdf | pdf2col | docx | docx_table | docx_header
RESUMES = [
    dict(
        file="meera_iyer", layout="pdf",
        name="Meera Iyer", email="meera.iyer@example.com", phone="+91 98450 11223",
        location="Bengaluru", links=["github.com/meera-iyer-demo"],
        summary="Data analyst moving into data science, with two years of experience building risk and customer models at a lending startup.",
        experience=[
            ("Data Analyst", "LendLeaf (fintech)", "Jul 2024 - Present", [
                "Built a logistic regression and XGBoost credit-default model in Python that cut bad-loan rate on new approvals by 9%.",
                "Wrote SQL queries on PostgreSQL to build weekly cohort and repayment tables for the risk team.",
                "Designed and analysed three A/B tests on loan-offer pricing using hypothesis tests and confidence intervals.",
                "Built Tableau dashboards for portfolio health used by the lending head every Monday.",
            ]),
            ("Data Science Intern", "Pinecart Retail", "Jan 2024 - Jun 2024", [
                "Trained a churn classifier with scikit-learn; evaluated it with ROC-AUC and precision-recall curves.",
            ]),
        ],
        projects=[("Loan default prediction", "Feature engineering and model evaluation on 200k loan records with pandas and NumPy; documented on GitHub.")],
        education=[("B.Tech, Computer Science", "PES University, Bengaluru", "2020 - 2024")],
        skills={"Languages": "Python, SQL", "Data": "pandas, NumPy, scikit-learn, XGBoost", "Analysis": "Statistics, A/B testing, Hypothesis testing", "Tools": "Tableau, PostgreSQL, Git"},
        certs=["AWS Certified Cloud Practitioner (2025)"],
    ),
    dict(
        file="rohan_das", layout="docx_table",
        name="Rohan Das", email="rohan.das@example.com", phone="+91 90510 44120",
        location="Kolkata", links=["linkedin.com/in/rohan-das-demo"],
        summary="Final-year computer science student who enjoys machine learning and has done one data internship.",
        experience=[
            ("Machine Learning Intern", "Brightlabs Analytics", "May 2025 - Jul 2025", [
                "Cleaned and explored a customer dataset with pandas and built a random forest classifier for lead scoring.",
                "Presented model results to the client using Matplotlib charts.",
            ]),
        ],
        projects=[
            ("Movie recommender", "Built a content-based recommender with TF-IDF and cosine similarity in Python."),
            ("House price prediction", "Linear and ridge regression with cross-validation on a Kaggle dataset."),
        ],
        education=[("B.Tech, Computer Science and Engineering", "Heritage Institute of Technology, Kolkata", "2022 - 2026 (expected)")],
        skills={"Programming": "Python, C++, SQL", "ML": "scikit-learn, Machine Learning, Deep Learning, NLP, Computer Vision", "Libraries": "pandas, NumPy, Matplotlib, TensorFlow", "Other": "Statistics, Power BI, AWS, Docker"},
        certs=["Google Data Analytics Certificate (2024)"],
    ),
    dict(
        file="ananya_kulkarni", layout="pdf2col",
        name="Ananya Kulkarni", email="ananya.k@example.com", phone="+91 99200 77881",
        location="Pune", links=[],
        summary="Business analyst with three years of reporting and dashboard experience in retail.",
        experience=[
            ("Business Analyst", "Shopwise Retail", "Jun 2022 - Present", [
                "Own weekly sales and inventory reporting for 140 stores using MS Excel and Power BI.",
                "Wrote SQL queries against the sales database to answer ad-hoc questions from category managers.",
                "Automated three manual Excel reports with Power Query, saving 6 hours a week.",
            ]),
        ],
        projects=[("Store footfall dashboard", "Power BI dashboard combining footfall sensors and sales data.")],
        education=[("B.Com", "Symbiosis College of Arts and Commerce, Pune", "2019 - 2022")],
        skills={"Tools": "MS Excel, Power BI, Power Query, SQL", "Skills": "Data visualization, Reporting, Stakeholder management"},
        certs=["Microsoft PL-300 Power BI Data Analyst (2023)"],
    ),
    dict(
        file="vikram_singh", layout="pdf",
        name="Vikram Singh", email="vikram.singh@example.com", phone="+91 98110 22334",
        location="Gurugram", links=["github.com/vikram-singh-demo"],
        summary="Backend engineer with four years of Java experience building payment services.",
        experience=[
            ("Software Engineer II", "Paynest", "Aug 2021 - Present", [
                "Built payment reconciliation microservices in Java and Spring Boot handling 2 million transactions a day.",
                "Designed MySQL schemas and tuned slow queries, cutting p95 latency by 40%.",
                "Wrote Python scripts to automate settlement reports.",
            ]),
        ],
        projects=[("Fraud rules engine", "Rule-based fraud checks in Java with Kafka streams.")],
        education=[("B.Tech, Information Technology", "Netaji Subhas University of Technology, Delhi", "2017 - 2021")],
        skills={"Languages": "Java, Python, SQL", "Frameworks": "Spring Boot, Kafka", "Cloud": "AWS, Docker, Kubernetes"},
        certs=[],
    ),
    dict(
        file="farah_khan", layout="docx_header",
        name="Farah Khan", email="farah.khan@example.com", phone="+91 98300 55667",
        location="Hyderabad", links=[],
        summary="Statistics postgraduate with research experience in survey analysis and forecasting.",
        experience=[
            ("Research Assistant", "Institute of Applied Statistics (fictional)", "Jul 2023 - Jun 2025", [
                "Ran regression, ANOVA and time-series forecasting in R on national survey data.",
                "Designed sampling plans and computed confidence intervals for state-level estimates.",
                "Wrote short Python scripts with pandas to reshape survey files.",
            ]),
        ],
        projects=[("Rainfall forecasting", "ARIMA and exponential smoothing models in R for monthly rainfall.")],
        education=[("M.Sc, Statistics", "University of Hyderabad", "2021 - 2023"), ("B.Sc, Mathematics", "Osmania University", "2018 - 2021")],
        skills={"Statistics": "Regression, ANOVA, Hypothesis testing, Time series", "Software": "R, Python, SPSS, MS Excel"},
        certs=[],
    ),
    dict(
        file="arjun_menon", layout="pdf",
        name="Arjun Menon", email="arjun.menon@example.com", phone="+91 94470 88990",
        location="Chennai", links=["scholar.example.org/arjun-menon"],
        summary="PhD researcher in natural language processing with industry internship experience.",
        experience=[
            ("Research Intern, NLP", "Lingua AI Labs", "May 2024 - Aug 2024", [
                "Fine-tuned transformer models in PyTorch for Indian-language text classification.",
                "Built evaluation pipelines in Python and reported F1 and calibration metrics.",
            ]),
            ("Doctoral Researcher", "IIT Madras", "Aug 2022 - Present", [
                "Published two papers on low-resource machine translation.",
                "Taught tutorials for the graduate machine learning course.",
            ]),
        ],
        projects=[("Sentiment analysis for Tamil", "Dataset of 50k reviews and a fine-tuned multilingual model.")],
        education=[("PhD, Computer Science (in progress)", "IIT Madras", "2022 - present"), ("M.Tech, Computer Science", "NIT Calicut", "2020 - 2022")],
        skills={"ML": "PyTorch, Transformers, NLP, Machine Learning, Statistics", "Programming": "Python, Bash", "Tools": "Git, Linux, Weights & Biases"},
        certs=[],
    ),
    # ---- sales
    dict(
        file="karan_mehta", layout="docx",
        name="Karan Mehta", email="karan.mehta@example.com", phone="+91 98200 33445",
        location="Mumbai", links=["linkedin.com/in/karan-mehta-demo"],
        summary="B2B SaaS account executive with four years of closing new business with retailers and distributors.",
        experience=[
            ("Account Executive", "Billbox Software", "Apr 2022 - Present", [
                "Closed 38 new mid-market accounts worth INR 2.1 crore in annual recurring revenue.",
                "Generated pipeline through cold calling and LinkedIn outreach, booking 25 demos a month.",
                "Negotiated multi-year contracts and pricing with owners and finance heads.",
                "Managed every lead and deal stage in HubSpot CRM.",
            ]),
            ("Sales Development Representative", "Retailink", "Jun 2020 - Mar 2022", [
                "Prospected distributors across Maharashtra and Gujarat; qualified 60+ leads a month.",
            ]),
        ],
        projects=[],
        education=[("BMS (Bachelor of Management Studies)", "University of Mumbai", "2017 - 2020")],
        skills={"Sales": "B2B sales, Lead generation, Cold calling, Negotiation, Closing", "Tools": "HubSpot, Salesforce, MS Excel", "Languages": "English, Hindi, Marathi, Gujarati"},
        certs=["HubSpot Inbound Sales Certification (2023)"],
    ),
    dict(
        file="pooja_sharma", layout="pdf",
        name="Pooja Sharma", email="pooja.sharma@example.com", phone="+91 97690 12121",
        location="Thane", links=[],
        summary="Retail sales associate with three years of in-store customer service and upselling experience.",
        experience=[
            ("Senior Sales Associate", "StyleHub Fashion", "Jan 2023 - Present", [
                "Top seller in the store for 7 of 12 months in 2025.",
                "Handled customer service, returns and billing on the POS system.",
                "Trained four new associates on product knowledge.",
            ]),
            ("Sales Associate", "Electro World", "Jun 2021 - Dec 2022", [
                "Sold home appliances and explained finance offers to customers.",
            ]),
        ],
        projects=[],
        education=[("B.A., Economics", "K.J. Somaiya College, Mumbai", "2018 - 2021")],
        skills={"Skills": "Customer service, Upselling, Retail sales, Communication", "Languages": "English, Hindi, Marathi"},
        certs=[],
    ),
    dict(
        file="nikhil_joshi", layout="pdf",
        name="Nikhil Joshi", email="nikhil.joshi@example.com", phone="+91 98922 67890",
        location="Mumbai", links=[],
        summary="Digital marketing executive focused on lead generation campaigns for B2B brands.",
        experience=[
            ("Digital Marketing Executive", "GrowthNest Agency", "Jul 2023 - Present", [
                "Ran LinkedIn and Google Ads lead generation campaigns for three B2B software clients.",
                "Built landing pages and email nurture sequences in HubSpot.",
                "Did market research on competitor positioning for client pitches.",
            ]),
        ],
        projects=[],
        education=[("BBA, Marketing", "NMIMS, Mumbai", "2020 - 2023")],
        skills={"Marketing": "Lead generation, SEO, Google Ads, LinkedIn Ads, Market research", "Tools": "HubSpot, Google Analytics, MS Excel, Canva"},
        certs=["Google Ads Search Certification (2024)"],
    ),
    dict(
        file="sneha_patil", layout="pdf2col",
        name="Sneha Patil", email="sneha.patil@example.com", phone="+91 96190 45454",
        location="Navi Mumbai", links=[],
        summary="Inside sales executive with two and a half years of phone-based B2B sales.",
        experience=[
            ("Inside Sales Executive", "OfficeKart Supplies", "Jun 2023 - Present", [
                "Cold calling 80+ small businesses a day to sell office supply contracts.",
                "Converted 14% of qualified leads; logged every call and deal in Salesforce.",
                "Negotiated volume discounts within approved limits.",
            ]),
            ("Telecaller", "QuickLoans", "Jan 2023 - May 2023", [
                "Outbound calls for personal loan leads.",
            ]),
        ],
        projects=[],
        education=[("B.Com", "D.Y. Patil College, Navi Mumbai", "2019 - 2022")],
        skills={"Sales": "Cold calling, B2B sales, Lead qualification, Negotiation", "Tools": "Salesforce, MS Excel", "Languages": "English, Hindi, Marathi"},
        certs=[],
    ),
    dict(
        file="aditi_rao", layout="docx",
        name="Aditi Rao", email="aditi.rao@example.com", phone="+91 99876 54321",
        location="Mumbai", links=["linkedin.com/in/aditi-rao-demo"],
        summary="MBA graduate in marketing with a sales internship at a software company.",
        experience=[
            ("Sales Intern", "CloudLedger", "Apr 2025 - Jun 2025", [
                "Researched 300 target accounts and wrote outreach emails for the sales team.",
                "Shadowed product demos and updated lead records in Zoho CRM.",
            ]),
        ],
        projects=[("Go-to-market plan", "Market research and pricing plan for a B2B payroll tool (MBA capstone).")],
        education=[("MBA, Marketing", "Welingkar Institute, Mumbai", "2024 - 2026 (expected)"), ("B.Sc, Physics", "Mithibai College", "2020 - 2023")],
        skills={"Business": "Market research, B2B sales, Lead generation, Presentation", "Tools": "Zoho CRM, MS Excel, PowerPoint"},
        certs=[],
    ),
    dict(
        file="imran_shaikh", layout="pdf",
        name="Imran Shaikh", email="imran.shaikh@example.com", phone="+91 98670 99887",
        location="Mumbai", links=[],
        summary="Real estate sales manager with five years of field sales and deal negotiation.",
        experience=[
            ("Sales Manager", "Skyline Realty", "Mar 2021 - Present", [
                "Closed 60+ residential deals worth INR 45 crore through site visits and follow-ups.",
                "Negotiated prices and payment plans with buyers and builders.",
                "Generated leads from property portals and channel partners.",
            ]),
        ],
        projects=[],
        education=[("B.Com", "Rizvi College, Mumbai", "2015 - 2018")],
        skills={"Skills": "Negotiation, Field sales, Lead generation, Client relationships, Closing", "Languages": "English, Hindi, Marathi"},
        certs=[],
    ),
    # ---- nursing
    dict(
        file="priya_ghosh", layout="pdf",
        name="Priya Ghosh", email="priya.ghosh@example.com", phone="+91 98310 24680",
        location="Kolkata", links=[],
        summary="Registered staff nurse with three years of ward and ICU experience.",
        experience=[
            ("Staff Nurse, ICU", "Eastern Heart Institute", "Jan 2024 - Present", [
                "Provide patient care for 2-3 critically ill patients per shift, including ventilated patients.",
                "Administer IV and oral medication and monitor for adverse reactions.",
                "Perform IV cannulation, wound care and central line dressing.",
                "Document all care in the hospital EMR.",
            ]),
            ("Staff Nurse, Surgical Ward", "City General Hospital", "Feb 2023 - Dec 2023", [
                "Pre- and post-operative care, wound dressing and catheter care for 8-10 patients per shift.",
            ]),
        ],
        projects=[],
        education=[("B.Sc Nursing", "College of Nursing, Medical College Kolkata", "2018 - 2022")],
        skills={"Clinical": "Patient care, Medication administration, Wound care, IV cannulation, Infection control", "Other": "EMR documentation, Bengali, Hindi, English"},
        certs=["Basic Life Support (BLS), valid to 2027", "ACLS (2024)", "Registered Nurse, West Bengal Nursing Council"],
    ),
    dict(
        file="sunita_mondal", layout="docx_table",
        name="Sunita Mondal", email="sunita.mondal@example.com", phone="+91 94330 13579",
        location="Howrah", links=[],
        summary="GNM nurse with four years of medical ward experience.",
        experience=[
            ("Staff Nurse", "Howrah District Hospital", "Mar 2022 - Present", [
                "Patient care for medical ward patients, vital signs and medication rounds.",
                "Wound care and dressing; assist doctors with procedures.",
                "Follow infection control protocols and hand hygiene audits.",
            ]),
        ],
        projects=[],
        education=[("GNM (General Nursing and Midwifery) Diploma", "Howrah School of Nursing", "2018 - 2021")],
        skills={"Clinical": "Patient care, Medication administration, Wound care, Infection control", "Languages": "Bengali, Hindi"},
        certs=["Registered Nurse (GNM), West Bengal Nursing Council"],
    ),
    dict(
        file="ritika_sen", layout="pdf",
        name="Ritika Sen", email="ritika.sen@example.com", phone="+91 90070 86420",
        location="Kolkata", links=[],
        summary="Newly qualified B.Sc Nursing graduate with a one-year hospital internship.",
        experience=[
            ("Nursing Intern", "Apex Multispeciality Hospital", "Aug 2025 - Present", [
                "Rotations in medicine, surgery and paediatrics under supervision.",
                "Assisted with medication administration and wound dressing.",
                "Practised IV cannulation on the skills lab and in the ward under supervision.",
            ]),
        ],
        projects=[("Hand hygiene audit", "Ward-level audit and teaching session on infection control.")],
        education=[("B.Sc Nursing", "West Bengal University of Health Sciences", "2021 - 2025")],
        skills={"Clinical": "Patient care, Wound dressing, Vital signs, Infection control", "Languages": "Bengali, Hindi, English"},
        certs=["Basic Life Support (BLS) (2025)"],
    ),
    dict(
        file="abhishek_roy", layout="pdf",
        name="Abhishek Roy", email="abhishek.roy@example.com", phone="+91 98740 11335",
        location="Kolkata", links=[],
        summary="Hospital pharmacist with three years of dispensing and medication counselling experience.",
        experience=[
            ("Clinical Pharmacist", "Lakeview Hospital", "May 2023 - Present", [
                "Review prescriptions for interactions and dosing errors before dispensing.",
                "Counsel patients on medication use at discharge.",
                "Maintain drug inventory and cold-chain records.",
            ]),
        ],
        projects=[],
        education=[("B.Pharm", "Jadavpur University", "2019 - 2023")],
        skills={"Pharmacy": "Medication review, Dispensing, Drug interactions, Patient counselling", "Other": "MS Excel, Bengali, English"},
        certs=["Registered Pharmacist, West Bengal Pharmacy Council"],
    ),
    dict(
        file="nasreen_begum", layout="docx_header",
        name="Nasreen Begum", email="nasreen.begum@example.com", phone="+91 97480 22446",
        location="Kolkata", links=[],
        summary="Medical laboratory technician with strong phlebotomy experience.",
        experience=[
            ("Lab Technician", "CarePoint Diagnostics", "Jun 2022 - Present", [
                "Perform phlebotomy for 60+ patients a day, including children and elderly patients.",
                "Process blood samples and run haematology analysers.",
                "Follow biomedical waste and infection control rules.",
            ]),
        ],
        projects=[],
        education=[("B.Sc, Medical Laboratory Technology", "Maulana Abul Kalam Azad University of Technology", "2018 - 2021")],
        skills={"Lab": "Phlebotomy, Sample processing, Haematology, Infection control", "Languages": "Bengali, Hindi, Urdu"},
        certs=[],
    ),
    dict(
        file="geeta_tudu", layout="pdf",
        name="Geeta Tudu", email="geeta.tudu@example.com", phone="+91 93390 77553",
        location="Durgapur", links=[],
        summary="Home care assistant with five years of caring for elderly and bedridden patients.",
        experience=[
            ("Home Care Assistant", "Golden Years Home Care", "Jan 2021 - Present", [
                "Daily patient care for elderly clients: bathing, feeding, mobility and bed-sore prevention.",
                "Remind clients to take their medicines and record vital signs for the visiting nurse.",
            ]),
        ],
        projects=[],
        education=[("Higher Secondary (Class 12)", "WBCHSE", "2016 - 2018"), ("Certificate in Home Health Aide", "Skill India (NSDC)", "2020")],
        skills={"Care": "Patient care, Elderly care, Vital signs, First aid", "Languages": "Bengali, Hindi, Santali"},
        certs=["First Aid certificate (2024)"],
    ),
]
