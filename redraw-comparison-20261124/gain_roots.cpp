// Identify district tipping shifts on a bounded log-odds swing domain.
// Coefficients are block turnout-weighted sums, grouped first by unit.
#include <cmath>
#include <vector>
#include <algorithm>
extern "C" void root_shifts(const int *labels, const double *unit, int n,
                            int order, double radius, double *roots) {
    std::vector<double> totals(38*(order+1), 0.0);
    for (int i=0;i<n;++i) {
        double *row=&totals[(labels[i]-1)*(order+1)];
        for (int j=0;j<=order;++j) row[j]+=unit[i*(order+1)+j];
    }
    for (int d=0;d<38;++d) {
        const double *row=&totals[d*(order+1)];
        auto margin=[&](double x) {
            double y=row[order];
            for(int j=order-1;j>=0;--j) y=y*x+row[j];
            return y;
        };
        double lo=-radius, hi=radius;
        for(int j=0;j<40;++j) {
            double mid=(lo+hi)/2;
            if(margin(mid)>0) hi=mid; else lo=mid;
        }
        roots[d]=(lo+hi)/2;
    }
}
