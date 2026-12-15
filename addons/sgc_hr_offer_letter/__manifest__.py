{
    'name': 'SGC HR: Offer Letter with online signature',
    'version': '19.0.1.0.0',
    'summary': 'Structured UAE offer letter on the applicant: print, email, read and e-sign online, signed copy by email',
    'category': 'Human Resources/Recruitment',
    'author': 'SGC TECH AI',
    'license': 'LGPL-3',
    'depends': ['hr_recruitment', 'portal', 'sgc_brand'],
    'data': [
        'data/data.xml',
        'report/offer_letter.xml',
        'views/hr_applicant_views.xml',
        'views/portal_templates.xml',
    ],
    'installable': True,
}
